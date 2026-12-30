/* ide_app.js -- Main Doomforge Desktop Studio Shell frontend controller &
 * headless_smoke end-to-end UI + 1440x900 multi-screen screenshot verifier.
 * Reuses /shared/{studio.css,schema_slice.js,decl_language.js,typed_inspector.js,page_keys.js}.
 * Pure 7-bit ASCII.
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

  var declSvc = (typeof SnapmapDecl !== 'undefined' && SnapmapDecl.create)
    ? SnapmapDecl.create(typeof DECL_SCHEMA !== 'undefined' ? DECL_SCHEMA : null)
    : null;

  if (typeof DfIdeViewport !== 'undefined' && DfIdeViewport.CAMERA_PRESETS && !DfIdeViewport.CAMERA_PRESETS.walk) {
    DfIdeViewport.CAMERA_PRESETS.walk = { label: 'Walk (83u Eye)', yaw: 0.0, pitch: -2.0, fov: 90.0, dist: 83.0 };
  }
  var viewport = DfIdeViewport.create({ canvas: byId('viewportCanvas') });
  if (typeof window.DoomforgeViewport === 'undefined' && viewport) {
    window.DoomforgeViewport = viewport;
  }
  if (window.DoomforgeViewport) {
    var dvp = window.DoomforgeViewport;
    dvp._p7State = dvp._p7State || { worldTool: null, worldToolOpts: null, worldScene: null, composerOverlays: {} };
    if (typeof dvp.setWorldTool !== 'function') {
      dvp.setWorldTool = function (toolName, toolOpts) {
        dvp._p7State.worldTool = toolName || 'select';
        dvp._p7State.worldToolOpts = toolOpts || null;
        return viewport ? viewport.requestFrame() : Promise.resolve(null);
      };
    }
    if (typeof dvp.setWorldScene !== 'function') {
      dvp.setWorldScene = function (sceneOrPreview) {
        dvp._p7State.worldScene = sceneOrPreview || null;
        return viewport ? viewport.requestFrame() : Promise.resolve(null);
      };
    }
    if (typeof dvp.setComposerOverlay !== 'function') {
      dvp.setComposerOverlay = function (domain, overlayData) {
        if (domain) dvp._p7State.composerOverlays[domain] = overlayData || null;
        return viewport ? viewport.requestFrame() : Promise.resolve(null);
      };
    }
  }
  var ws = DfIdeWorkspace;

  var DOMAIN_VISUALS = {
    scene:    { icon: 'folder-tree', tone: 'blue' },
    md6:      { icon: 'skull', tone: 'rust' },
    weapons:  { icon: 'crosshair', tone: 'rust' },
    material: { icon: 'swatch-book', tone: 'violet' },
    audio:    { icon: 'volume-2', tone: 'teal' },
    world:    { icon: 'layers', tone: 'module' },
    hud:      { icon: 'film', tone: 'violet' },
    gameplay: { icon: 'workflow', tone: 'gold' }
  };

  var DOMAIN_TITLES = {
    scene:    'Files',
    md6:      'Actors',
    weapons:  'Weapons & Skins',
    material: 'Materials & FX',
    audio:    'Audio',
    world:    'Worlds',
    hud:      'HUD & UI',
    gameplay: 'Gameplay'
  };

  var state = {
    theme: document.documentElement.classList.contains('dark') ? 'dark' : 'light',
    windowMaximized: false,
    headlessSmoke: false,
    hasScreenshotTarget: false,
    hasScreenshotDir: false,
    modDir: '',
    modName: '',
    modSalt: '',
    undoCount: 0,
    files: [],
    installedMods: [],
    stockItems: [],
    unitCatalog: { ok: true, buildOk: true, unitCount: 0, unreferencedCount: 0, units: [], unreferencedFiles: [], fileReasons: {} },
    collapsedAssetGroups: {},
    expandedUnits: {},
    pendingUnitFileLoad: null,
    pendingExplicitFileOpen: '',
    justOpenedProject: false,
    unitHashPending: false,
    leftTab: 'assets',
    searchFilter: '',
    openRelPath: '',
    openCategory: 'text',
    openEditable: false,
    openBinaryFormat: '',
    openHexPreview: '',
    openFileSize: 0,
    savedContent: '',
    dirty: false,
    reqSeq: 1,
    secondaryCode: {
      open: false,
      widthPct: 50,
      target: '',
      relPath: '',
      category: 'text',
      editable: false,
      binaryFormat: '',
      savedContent: '',
      content: '',
      dirty: false,
      compileTimer: null
    },
    modSearch: {
      caseSens: false,
      wholeWord: false,
      regex: false,
      activeReqId: 0,
      activeRefReqId: 0
    },
    paletteSymbols: {
      activeReqId: 0,
      relPath: '',
      symbols: [],
      onUpdate: null
    },
    cstFields: [],
    typedInspectorInst: null,
    lastVerify: null,
    problemFilter: 'all',
    problemsExpanded: false,
    proposals: [],
    activeDomain: 'scene',
    matFxMode: 'material',
    activeSubTab: 'code',
    openMenuId: '',
    menuTrack: false,
    coopSimEnabled: true,
    autoExpandProblems: true,
    explorerMode: 'tree',
    expandedFolders: {},
    dockTab: 'problems',
    lastFixCount: 0,
    propFilter: '',
    propModifiedOnly: false,
    propCollapsed: {},
    propBaseline: {},
    propGridStats: null,
    crumbParts: [],
    breakpoints: {},
    visualInspector: null,
    wbHostListener: null,
    pendingStudioView: null,
    openTabs: [],
    activeTabId: '',
    defaultEditorMode: 'adaptive',
    lastSimResult: null,
    simRunning: false,
    simTicksChoice: 300,
    eventWaiters: {}
  };

  var modals = DfIdeModals.create({
    byId: byId,
    post: post,
    toast: toast,
    onThemeSelect: function (nextTheme) {
      applyThemeUi(nextTheme, true);
    },
    onPreferencesChange: function (prefs) {
      state.coopSimEnabled = prefs.coopSimEnabled !== false;
      state.autoExpandProblems = prefs.autoExpandProblems !== false;
      state.defaultEditorMode = (prefs.defaultEditorMode === 'code') ? 'code' : 'adaptive';
    },
    onCreateAssetFile: function (relPath, content) {
      if (!relPath) return;
      post({ cmd: 'createFile', relPath: relPath, content: content });
    }
  });
  state.defaultEditorMode = (modals.getPreferences().defaultEditorMode === 'code') ? 'code' : 'adaptive';

  function selectCodeLines(relPath, startLine, endLine, colOpt) {
    var rel = String(relPath || '').replace(/\\/g, '/');
    if (!rel) return;
    var sLn = Math.max(1, parseInt(startLine, 10) || 1);
    var eLn = Math.max(sLn, parseInt(endLine, 10) || sLn);
    function applySel() {
      var act = getActiveTab();
      if (act && act.viewMode === 'visual') {
        setTabViewMode(act.supportsSplit ? 'split' : 'code');
      }
      switchSubTab('code');
      if (codeIntel) {
        codeIntel.revealRange(sLn, eLn, { unfold: true, flash: true, col1Based: colOpt || 0 });
        return;
      }
      var ta = byId('codeTextarea');
      if (!ta) return;
      var lines = (ta.value || '').split('\n');
      var off0 = 0;
      for (var i = 0; i < Math.min(sLn - 1, lines.length); i++) off0 += lines[i].length + 1;
      var off1 = off0;
      for (var j = sLn - 1; j < Math.min(eLn, lines.length); j++) {
        off1 += lines[j].length + (j + 1 < Math.min(eLn, lines.length) ? 1 : 0);
      }
      ta.focus();
      ta.setSelectionRange(off0, off1);
      var lineH = 19;
      ta.scrollTop = Math.max(0, (sLn - 4) * lineH);
      if (byId('cursorLineCol')) byId('cursorLineCol').textContent = 'Ln ' + sLn + ', Col 1';
    }
    var actNow = getActiveTab();
    if (actNow && actNow.kind === 'unit' && unitTabHasMember(actNow, rel)) {
      if (actNow.relPath && actNow.relPath.toLowerCase() === rel.toLowerCase()) {
        applySel();
      } else if (actNow.memberBuffers && actNow.memberBuffers[rel.toLowerCase()]) {
        switchUnitTabMember(actNow, rel);
        applySel();
      } else {
        waitForKind('fileLoaded', 4000).then(applySel).catch(function () {});
        switchUnitTabMember(actNow, rel);
      }
      return;
    }
    var existing = findExactTab('file:' + rel.toLowerCase()) || findTab('file:' + rel.toLowerCase());
    if (existing) {
      if (existing.kind === 'unit' && (!existing.relPath || existing.relPath.toLowerCase() !== rel.toLowerCase())) {
        if (existing.memberBuffers && existing.memberBuffers[rel.toLowerCase()]) {
          switchUnitTabMember(existing, rel);
          applySel();
        } else {
          waitForKind('fileLoaded', 4000).then(applySel).catch(function () {});
          switchUnitTabMember(existing, rel);
        }
        return;
      }
      activateTab(existing.id);
      applySel();
    } else {
      waitForKind('fileLoaded', 4000).then(applySel).catch(function () {});
      openProjectFile(rel, true);
    }
  }

  var visualHost = {
    byId: byId,
    post: post,
    toast: toast,
    logOutput: function (t, tone) { logOutput(t, tone); },
    escapeHtml: escapeHtml,
    iconSvg: ws.iconSvg,
    toneIcon: ws.toneIcon,
    fuzzyMatch: ws.fuzzyMatch,
    getOpenRelPath: function () { return state.openRelPath; },
    getOpenContent: function () {
      if (codeIntel) return codeIntel.getCanonicalText();
      var ta = byId('codeTextarea');
      return ta ? ta.value : state.savedContent;
    },
    getDeclFiles: function () {
      return state.files.filter(function (f) { return /\.decl$/i.test(f.path); }).map(function (f) { return f.path; });
    },
    hasFile: function (rel) {
      return state.files.some(function (f) { return f.path === rel; });
    },
    showSubTab: function (st) { switchSubTab(st, true); },
    showOutput: function () { setDockTab('output', true); },
    setInspector: function (spec) {
      state.visualInspector = spec || null;
      syncInspectorBadge();
      if (state.activeSubTab === 'properties') renderPropertyGridNow();
    },
    isInspectorOwner: function (owner) {
      return !!(state.visualInspector && state.visualInspector.owner === owner);
    },
    onModeChanged: function () {
      syncEditorHeader();
    },
    selectCodeLines: selectCodeLines
  };

  var vscript = (typeof DfVscript !== 'undefined' && DfVscript.create) ? DfVscript.create(visualHost) : null;
  var timeline = (typeof DfTimeline !== 'undefined' && DfTimeline.create) ? DfTimeline.create(visualHost) : null;
  window.DfIdeVscript = vscript;
  window.DfIdeTimeline = timeline;

  var codeIntel = (typeof window.DoomforgeCodeIntel !== 'undefined' && window.DoomforgeCodeIntel && window.DoomforgeCodeIntel.create)
    ? window.DoomforgeCodeIntel.create({
        byId: byId,
        post: post,
        toast: toast,
        ws: ws,
        getState: function () {
          return {
            openRelPath: state.openRelPath,
            openCategory: state.openCategory,
            openEditable: state.openEditable,
            modDir: state.modDir,
            files: state.files,
            stockItems: state.stockItems,
            breakpoints: state.breakpoints,
            lastVerify: state.lastVerify,
            theme: state.theme
          };
        },
        onDirtyChange: function () {
          var cur = codeIntel ? codeIntel.getCanonicalText() : (byId('codeTextarea') ? byId('codeTextarea').value : '');
          setDirtyState(state.openEditable && cur !== state.savedContent);
          scheduleSecondaryCompiledRefresh();
        },
        onDiagnosticsChange: function () {
          renderProblemsList();
        },
        onCursorChange: function (ln, col, cursorCount) {
          if (byId('cursorLineCol')) {
            byId('cursorLineCol').textContent = 'Ln ' + ln + ', Col ' + col +
              (cursorCount && cursorCount > 1 ? ' (' + cursorCount + ' cursors)' : '');
          }
          if (vscript && state.openRelPath && /\.lua$/i.test(state.openRelPath)) {
            vscript.highlightLuaLine(state.openRelPath, ln);
          }
        },
        onOpenGotoLine: function () {
          openPalette(':');
        },
        onFindReferences: function (req) {
          triggerModReferencesSearch(req);
        },
        onRenameApplied: function (rres) {
          if (!rres) return;
          if (rres.renamedFileFrom && rres.renamedFileTo) {
            var fromLow = normalizeTreePath(rres.renamedFileFrom).toLowerCase();
            var toNorm = normalizeTreePath(rres.renamedFileTo);
            for (var fi = 0; fi < state.files.length; fi++) {
              if (normalizeTreePath(state.files[fi].path).toLowerCase() === fromLow) {
                state.files[fi].path = toNorm;
              }
            }
            for (var ti = 0; ti < state.openTabs.length; ti++) {
              var tb = state.openTabs[ti];
              if (tb.relPath && normalizeTreePath(tb.relPath).toLowerCase() === fromLow) {
                tb.relPath = toNorm;
                if (tb.kind === 'file') {
                  var oldId = tb.id;
                  tb.id = 'file:' + toNorm.toLowerCase();
                  tb.title = toNorm.slice(toNorm.lastIndexOf('/') + 1);
                  if (state.activeTabId === oldId) state.activeTabId = tb.id;
                }
              }
            }
            if (normalizeTreePath(state.openRelPath).toLowerCase() === fromLow) {
              state.openRelPath = toNorm;
            }
            renderProjectTree();
            renderDocTabstrip();
            renderBreadcrumb();
          }
          if (typeof rres.activeBufferText === 'string') {
            state.savedContent = rres.activeBufferText.replace(/\r\n/g, '\n');
            setDirtyState(false);
          }
          if (state.secondaryCode.open && state.secondaryCode.relPath) {
            loadSecondaryCodeTarget(state.secondaryCode.relPath);
          }
          requestUnitCatalogRefresh(state.activeSubTab === 'closure');
          logOutput(rres.message || ('Renamed `' + (rres.oldName || '') + '` -> `' + (rres.newName || '') + '` across ' + (rres.fileCount || 1) + ' file(s)'), 'ok');
        },
        onToggleBreakpoint: function (ln) {
          if (!state.openRelPath || !/\.lua$/i.test(state.openRelPath)) return;
          var arr = state.breakpoints[state.openRelPath] || [];
          var at = arr.indexOf(ln);
          if (at >= 0) arr.splice(at, 1); else arr.push(ln);
          if (arr.length) state.breakpoints[state.openRelPath] = arr; else delete state.breakpoints[state.openRelPath];
          logOutput((at >= 0 ? 'Removed' : 'Set') + ' marker ' + state.openRelPath + ':' + ln, '');
        },
        onJumpToVisualNode: function (nodeId, kindHint) {
          if (kindHint === 'section' || kindHint === 'brush' || kindHint === 'visual') {
            if (state.activeDomain === 'scene') switchDomainWorkbench('md6');
            else switchSubTab('visual');
            toast('Jumped to visual section ' + nodeId, 'info');
            return;
          }
          if (vscript) {
            vscript.setMode(kindHint === 'state' || kindHint === 'fsm' ? 'fsm' : 'logic');
          }
          switchSubTab('logic');
          if (vscript && vscript.selectItems) vscript.selectItems([nodeId]);
        },
        onOpenModFile: function (relPath, line, col) {
          selectCodeLines(relPath, line || 1, line || 1, col || 1);
        },
        onOpenStockInspect: function (stockMsg) {
          var sp = stockMsg.stockPath || stockMsg.resourcePath || '';
          openStockTab(sp, stockMsg.preview || '', {
            stockPath: sp,
            overrideRelPath: stockMsg.overrideRelPath || '',
            canOverride: !!stockMsg.canOverride,
            policy: stockMsg.policy || 'read',
            container: stockMsg.container || 'gameresources',
            sha256: stockMsg.sha256 || '',
            size: stockMsg.size || 0
          });
        },
        onStockOverridden: function (msg) {
          var rp = msg.relPath;
          if (!rp) return;
          if (!state.files.some(function (f) { return f.path.toLowerCase() === rp.toLowerCase(); })) {
            state.files.push({ path: rp, size: (msg.content || '').length, category: 'decl' });
            state.files.sort(function (a, b) { return a.path.toLowerCase() < b.path.toLowerCase() ? -1 : 1; });
            renderProjectTree();
          }
          post({ cmd: 'readFile', relPath: rp });
        },
        onApplyVerifyQuickFix: function (diagIndex) {
          post({ cmd: 'applyQuickFix', diagIndex: diagIndex, fixAll: false });
        }
      })
    : null;
  window.DfIdeCodeIntel = codeIntel;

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

  function waitFrames(ms) {
    return new Promise(function (resolve) {
      requestAnimationFrame(function () {
        requestAnimationFrame(function () {
          setTimeout(resolve, ms || 60);
        });
      });
    });
  }

  async function waitUntil(pred, timeoutMs) {
    var deadline = Date.now() + (timeoutMs || 5000);
    while (Date.now() < deadline) {
      try { if (pred()) return true; } catch (e) {}
      await waitFrames(20);
    }
    return !!pred();
  }

  /* Theme Sync (studio.css :root vs :root.dark + Win32 DWM titlebar) */
  function applyThemeUi(themeName, notifyHost) {
    var isDark = (themeName !== 'light');
    state.theme = isDark ? 'dark' : 'light';
    document.documentElement.classList.toggle('dark', isDark);
    var setSel = byId('setThemeSelect');
    if (setSel && setSel.value !== state.theme) {
      setSel.value = state.theme;
    }
    if (notifyHost) {
      post({ cmd: 'setTheme', theme: state.theme });
    }
    viewport.requestFrame();
  }

  function applyWindowState(maximized) {
    state.windowMaximized = !!maximized;
    var rootEl = byId('ideRoot');
    if (rootEl) rootEl.classList.toggle('is-maximized', state.windowMaximized);
    var maxBtn = byId('winMax');
    if (maxBtn) {
      var lbl = state.windowMaximized ? 'Restore' : 'Maximize';
      maxBtn.title = lbl;
      maxBtn.setAttribute('aria-label', lbl);
    }
    var maxUse = byId('winMaxUse');
    if (maxUse) {
      maxUse.setAttribute('href', state.windowMaximized ? '#icon-copy' : '#icon-square');
    }
  }

  function verifyWindowChromeDom() {
    var bar = byId('topCommandBar');
    var wc = byId('winControls');
    var bMin = byId('winMin');
    var bMax = byId('winMax');
    var bClose = byId('winClose');
    var rz = document.querySelectorAll('#ideRoot > .rz[data-hit]');
    if (!bar || !wc || !bMin || !bMax || !bClose) {
      throw new Error('Missing Snapmap+-styled .win-controls (#winMin, #winMax, #winClose) inside #topCommandBar');
    }
    if (wc.parentElement !== bar) {
      throw new Error('.win-controls must sit directly inside #topCommandBar');
    }
    if (rz.length !== 8) {
      throw new Error('Expected 8 frameless resize hit-strips (.rz), got ' + rz.length);
    }
    var barRc = bar.getBoundingClientRect();
    var wcRc = wc.getBoundingClientRect();
    var closeRc = bClose.getBoundingClientRect();
    var minW = Math.round(bMin.getBoundingClientRect().width);
    var maxW = Math.round(bMax.getBoundingClientRect().width);
    var closeW = Math.round(closeRc.width);
    var flushTop = Math.round(barRc.top) === 0 && Math.round(wcRc.top) === 0;
    var flushRight = Math.abs(Math.round(closeRc.right) - Math.round(barRc.right)) <= 1;
    var logoEl = byId('brandOrgLogo');
    var logoRc = logoEl ? logoEl.getBoundingClientRect() : null;
    var logoOk = !!(logoEl && logoRc && Math.round(logoRc.width) === 16 && Math.round(logoRc.height) === 16 &&
                    String(logoEl.getAttribute('src') || '').indexOf('data:image/') === 0);
    var cmdBtn = byId('btnCommandPalette');
    var togBtn = byId('btnToggleProblems');
    var dockCmdOk = !!(cmdBtn && togBtn && cmdBtn.closest('#problemsBarHead .df-dock-actions') &&
                       cmdBtn.getBoundingClientRect().right <= togBtn.getBoundingClientRect().left + 2);
    var topCleanOk = !byId('btnSaveTop') && !byId('btnActiveMod') && !byId('btnVerify') &&
                     !document.querySelector('#topCommandBar #btnCommandPalette') &&
                     document.querySelectorAll('#topCommandBar .btn').length === 0;
    var winBorderlessOk = getComputedStyle(bMin).borderTopWidth === '0px' &&
                          getComputedStyle(bMax).borderTopWidth === '0px' &&
                          getComputedStyle(bClose).borderTopWidth === '0px';
    var cmdkCleanOk = !document.querySelector('.df-cmdk-foot') &&
                      !!byId('btnCloseCmdk') &&
                      !document.querySelector('.df-cmdk-input-row .df-kbd');
    var modalEls = document.querySelectorAll('.modal-overlay > .modal');
    var modalsUnifiedOk = modalEls.length > 0;
    var modalIssues = [];
    for (var mi = 0; mi < modalEls.length; mi++) {
      var mm = modalEls[mi];
      var mClsOk = mm.classList.contains('st-modal') || mm.classList.contains('settings-modal');
      var mRad = getComputedStyle(mm).borderTopLeftRadius;
      var mClose = mm.querySelector('.btn.icon');
      if (!mClsOk || mRad !== '6px' || !mClose) {
        modalsUnifiedOk = false;
        modalIssues.push({ id: mm.parentElement ? mm.parentElement.id : '', clsOk: mClsOk, radius: mRad, hasClose: !!mClose });
      }
    }
    var menuIconsCount = document.querySelectorAll('#appMenus .menu-popup svg').length;
    var viewPopup = byId('menu-view');
    var viewWasHidden = viewPopup ? viewPopup.hidden : true;
    if (viewPopup) viewPopup.hidden = false;
    var rcReset = byId('menuViewResetCam') ? getComputedStyle(byId('menuViewResetCam')).paddingLeft : '';
    var rcTurn = byId('menuViewTurntable') ? getComputedStyle(byId('menuViewTurntable')).paddingLeft : '';
    if (viewPopup && viewWasHidden) viewPopup.hidden = true;
    var viewAlignOk = (rcReset !== '' && rcReset === rcTurn);
    if (!flushTop || !flushRight || minW !== 38 || maxW !== 38 || closeW !== 38 || Math.round(barRc.height) < 35 ||
        !logoOk || !dockCmdOk || !topCleanOk || !winBorderlessOk || !cmdkCleanOk || !modalsUnifiedOk ||
        menuIconsCount !== 0 || !viewAlignOk) {
      throw new Error('Frameless topCommandBar / .win-controls geometry mismatch: ' + JSON.stringify({
        barTop: barRc.top, barRight: barRc.right, barHeight: barRc.height,
        wcTop: wcRc.top, closeRight: closeRc.right, minW: minW, maxW: maxW, closeW: closeW,
        logoOk: logoOk, dockCmdOk: dockCmdOk, topCleanOk: topCleanOk,
        winBorderlessOk: winBorderlessOk, cmdkCleanOk: cmdkCleanOk,
        modalsUnifiedOk: modalsUnifiedOk, modalIssues: modalIssues,
        menuIconsCount: menuIconsCount, viewAlignOk: viewAlignOk, rcReset: rcReset, rcTurn: rcTurn
      }));
    }
    return {
      barTop: Math.round(barRc.top),
      barWidth: Math.round(barRc.width),
      barHeight: Math.round(barRc.height),
      winControlsFlushRight: flushRight,
      buttonWidths: [minW, maxW, closeW],
      resizeStripCount: rz.length,
      logoOk: logoOk,
      dockCmdOk: dockCmdOk,
      topCleanOk: topCleanOk,
      winBorderlessOk: winBorderlessOk,
      cmdkCleanOk: cmdkCleanOk,
      modalsUnifiedOk: modalsUnifiedOk,
      menuIconsCount: menuIconsCount,
      viewAlignOk: viewAlignOk
    };
  }

  async function runEmptyLaunchHeadlessSmoke() {
    var receipt = {
      cmd: 'headlessSmokeDone',
      ok: false,
      emptyLaunch: true,
      theme: state.theme,
      modDir: state.modDir,
      activeModLabel: '',
      windowChrome: null,
      emptyViewport: null,
      webglPerf: null,
      screenshotsCaptured: [],
      error: ''
    };
    try {
      await waitFrames(80);
      var chromeInfo = verifyWindowChromeDom();
      var maxP1 = waitForKind('windowState', 3000);
      byId('winMax').click();
      var ws1 = await maxP1;
      var rzHiddenWhenMax = getComputedStyle(document.querySelector('#ideRoot > .rz')).display === 'none';
      var iconWhenMax = byId('winMaxUse').getAttribute('href');
      var maxP2 = waitForKind('windowState', 3000);
      byId('winMax').click();
      var ws2 = await maxP2;
      var iconWhenRestored = byId('winMaxUse').getAttribute('href');
      if (!ws1.maximized || ws2.maximized || !rzHiddenWhenMax || iconWhenMax !== '#icon-copy' || iconWhenRestored !== '#icon-square') {
        throw new Error('Window maximize/restore state toggle failed');
      }
      chromeInfo.maximizeToggleOk = true;
      receipt.windowChrome = chromeInfo;

      receipt.activeModLabel = state.modDir ? (state.modName || 'Untitled Mod') : 'No Mod Open';
      if (state.modDir !== '' || receipt.activeModLabel !== 'No Mod Open') {
        throw new Error('Expected cold launch No Mod Open, got modDir=' + state.modDir + ' label=' + receipt.activeModLabel);
      }

      var emptyWsEl = byId('emptyWorkspaceState');
      var tabBarEl = byId('docTabstripBar');
      var visStageEl = byId('visualStageHost');
      var edPanelEl = byId('editorPanel');
      var emptyRc = emptyWsEl ? emptyWsEl.getBoundingClientRect() : null;
      receipt.emptyWorkspace = {
        openTabCount: state.openTabs.length,
        emptyWorkspaceVisible: !!(emptyWsEl && !emptyWsEl.hidden && emptyRc && emptyRc.width > 300 && emptyRc.height > 200),
        docTabstripHidden: !!(tabBarEl && tabBarEl.hidden),
        viewportHidden: !!(visStageEl && visStageEl.hidden),
        inspectorHidden: !!(edPanelEl && edPanelEl.hidden),
        hasOpenModBtn: !!byId('btnEmptyOpenMod'),
        hasNewModBtn: !!byId('btnEmptyNewMod'),
        noLegacyDomainTabs: !byId('domainTabstrip')
      };
      if (receipt.emptyWorkspace.openTabCount !== 0 ||
          !receipt.emptyWorkspace.emptyWorkspaceVisible ||
          !receipt.emptyWorkspace.docTabstripHidden ||
          !receipt.emptyWorkspace.viewportHidden ||
          !receipt.emptyWorkspace.inspectorHidden ||
          !receipt.emptyWorkspace.hasOpenModBtn ||
          !receipt.emptyWorkspace.hasNewModBtn ||
          !receipt.emptyWorkspace.noLegacyDomainTabs) {
        throw new Error('Option B cold-launch empty workspace check failed: ' + JSON.stringify(receipt.emptyWorkspace));
      }

      var shotName = state.theme === 'dark' ? 'doomforge_empty_stage_dark.png' : 'doomforge_empty_stage_light.png';
      if (state.hasScreenshotDir) {
        await captureNamedScreenshot(shotName);
        receipt.screenshotsCaptured.push(shotName);
      } else if (state.hasScreenshotTarget) {
        await captureNamedScreenshot('');
      }
      receipt.ok = true;
    } catch (err) {
      receipt.ok = false;
      receipt.error = String(err && err.message ? err.message : err);
    }
    post(receipt);
  }

  /* -------------------------------------------------------------------------
   * App Menus (.app-menus: File, Tools, View, Settings)
   * ------------------------------------------------------------------------- */
  function closeMenus(keepTrack) {
    var labels = document.querySelectorAll('#appMenus .menu-label');
    for (var i = 0; i < labels.length; i++) {
      labels[i].classList.remove('open');
      if (labels[i].hasAttribute('aria-expanded')) labels[i].setAttribute('aria-expanded', 'false');
    }
    var popups = document.querySelectorAll('#appMenus .menu-popup');
    for (var j = 0; j < popups.length; j++) {
      popups[j].hidden = true;
    }
    state.openMenuId = '';
    if (!keepTrack) state.menuTrack = false;
  }

  function openMenu(menuId, focusFirst) {
    if (!menuId) { closeMenus(false); return; }
    closeMenus(true);
    var btn = document.querySelector('#appMenus .menu-label[data-menu="' + menuId + '"]');
    var popup = byId('menu-' + menuId);
    if (!btn || !popup) return;
    state.openMenuId = menuId;
    state.menuTrack = true;
    btn.classList.add('open');
    btn.setAttribute('aria-expanded', 'true');
    popup.hidden = false;
    if (focusFirst) {
      var first = popup.querySelector('button:not([disabled])');
      if (first) first.focus();
    }
  }

  function toggleMenu(menuId) {
    if (state.openMenuId === menuId) closeMenus(false);
    else openMenu(menuId, false);
  }

  /* -------------------------------------------------------------------------
   * Quiet Active Mod Title/Status & Left Project Tree (Zero Redundant .pf-kind Badges)
   * ------------------------------------------------------------------------- */
  function renderActiveModHeader() {
    document.title = state.modDir ? ('Doomforge - ' + (state.modName || 'Untitled Mod')) : 'Doomforge';
    var pathSt = byId('activeModPathStatus');
    if (pathSt) pathSt.textContent = state.modDir ? ((state.modName ? state.modName + ' - ' : '') + state.modDir) : 'No mod open';
    modals.setInstalledMods(state.installedMods, state.modDir);
    renderBreadcrumb();
  }

  function openProjectFile(relPath, forceStandalone) {
    if (!relPath) return;
    var norm = normalizeTreePath(relPath);
    var existingExact = findExactTab('file:' + norm.toLowerCase());
    if (existingExact) {
      activateTab(existingExact.id);
      return;
    }
    if (!forceStandalone) {
      var existingAny = findTab('file:' + norm.toLowerCase());
      if (existingAny) {
        activateTab('file:' + norm.toLowerCase());
        return;
      }
    }
    if (window.DoomforgeViewport && typeof window.DoomforgeViewport.setComposerOverlay === 'function') {
      window.DoomforgeViewport.setComposerOverlay('none', null);
    }
    state.pendingExplicitFileOpen = norm.toLowerCase();
    post({ cmd: 'readFile', relPath: norm });
  }

  var UNIT_GROUP_ORDER = ['demons', 'playable', 'weapons', 'huds', 'worlds', 'props', 'shared'];
  var UNIT_GROUP_META = {
    demons:   { label: 'Demons & Actors',    icon: 'skull',     tone: 'rust' },
    playable: { label: 'Playable Demons',    icon: 'skull',     tone: 'rust' },
    weapons:  { label: 'Weapons & Gear',     icon: 'crosshair', tone: 'rust' },
    huds:     { label: 'HUDs & Player',      icon: 'film',      tone: 'violet' },
    worlds:   { label: 'World Rooms',        icon: 'layers',    tone: 'module' },
    props:    { label: 'Props & Logic',      icon: 'box',       tone: 'blue' },
    shared:   { label: 'Shared & Map Rules', icon: 'workflow',  tone: 'gold' }
  };

  function unitVisual(unit) {
    if (!unit) return { icon: 'box', tone: 'blue' };
    var rt = String(unit.root || '').toLowerCase();
    if (rt.indexOf('asset/player_skins/') === 0) return { icon: 'shirt', tone: 'violet' };
    if (rt.indexOf('asset/crosshairs/') === 0) return { icon: 'crosshair', tone: 'violet' };
    if (rt.indexOf('asset/fonts/') === 0) return { icon: 'type', tone: 'blue' };
    var grp = String(unit.group || '').toLowerCase();
    if (grp === 'demons' || grp === 'enemies' || grp === 'playable') return { icon: 'skull', tone: 'rust' };
    if (grp === 'weapons') return { icon: 'crosshair', tone: 'rust' };
    if (grp === 'huds') return { icon: 'film', tone: 'violet' };
    if (grp === 'worlds') return { icon: 'layers', tone: 'module' };
    if (grp === 'shared') return { icon: 'workflow', tone: 'gold' };
    var dom = String(unit.domain || '').toLowerCase();
    if (dom === 'material') return { icon: 'swatch-book', tone: 'violet' };
    if (dom === 'audio') return { icon: 'volume-2', tone: 'teal' };
    if (dom === 'gameplay') return { icon: 'workflow', tone: 'gold' };
    return { icon: 'box', tone: 'blue' };
  }

  function formatUnitBytes(bytes) {
    var n = Number(bytes || 0);
    if (!isFinite(n) || n <= 0) return '0 B';
    if (n < 1024) return n + ' B';
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB';
    return (n / (1024 * 1024)).toFixed(2) + ' MB';
  }

  function humanUnitKind(kindStr) {
    var k = String(kindStr || '').toLowerCase();
    if (k === 'module') return 'Room Module';
    if (k === 'toybox') return 'Toybox Asset';
    if (k === 'entity') return 'Entity Slice';
    if (k === 'asset') return 'Player Asset';
    if (k === 'support') return 'Shared Support';
    if (k === 'map') return 'Map Rules';
    if (k === 'draft') return 'Authoring Draft';
    return 'Unit Slice';
  }

  function humanMemberRole(roleStr) {
    var r = String(roleStr || '').toLowerCase();
    if (r === 'primary') return 'Primary';
    if (r === 'script') return 'Script';
    if (r === 'decl') return 'Decl';
    if (r === 'model') return '3D Model';
    if (r === 'anim') return 'Animation';
    if (r === 'material') return 'Material';
    if (r === 'texture') return 'Texture';
    if (r === 'audio') return 'Audio';
    if (r === 'ui') return 'UI / Font';
    if (r === 'studio') return 'Studio Draft';
    return 'Asset';
  }

  function findUnitByRoot(rootStr) {
    var want = String(rootStr || '').toLowerCase();
    if (!want || !state.unitCatalog || !Array.isArray(state.unitCatalog.units)) return null;
    for (var i = 0; i < state.unitCatalog.units.length; i++) {
      var u = state.unitCatalog.units[i];
      if (String(u.root || u.id || '').toLowerCase() === want) return u;
    }
    return null;
  }

  function findUnitByPrimaryFile(relPath) {
    var want = normalizeTreePath(relPath).toLowerCase();
    if (!want || !state.unitCatalog || !Array.isArray(state.unitCatalog.units)) return null;
    for (var i = 0; i < state.unitCatalog.units.length; i++) {
      var u = state.unitCatalog.units[i];
      if (normalizeTreePath(u.primaryFile || '').toLowerCase() === want) return u;
    }
    return null;
  }

  function unitTabHasMember(tab, relPath) {
    if (!tab || tab.kind !== 'unit' || !Array.isArray(tab.members)) return false;
    var want = normalizeTreePath(relPath).toLowerCase();
    for (var i = 0; i < tab.members.length; i++) {
      if (normalizeTreePath(tab.members[i].path || '').toLowerCase() === want) return true;
    }
    return false;
  }

  function fileReasonTooltip(relPath) {
    var norm = normalizeTreePath(relPath);
    var frMap = (state.unitCatalog && state.unitCatalog.fileReasons) ? state.unitCatalog.fileReasons : null;
    if (frMap && frMap[norm]) {
      var fr = frMap[norm];
      var owner = fr.rootTitle || fr.root || 'Unit slice';
      var extra = (fr.rootsCount > 1) ? (' [shared across ' + fr.rootsCount + ' assets]') : '';
      var via = fr.via ? (' via ' + fr.via) : '';
      return norm + ' - Asset: ' + owner + extra + via;
    }
    var unref = (state.unitCatalog && Array.isArray(state.unitCatalog.unreferencedFiles)) ? state.unitCatalog.unreferencedFiles : [];
    for (var i = 0; i < unref.length; i++) {
      if (normalizeTreePath(unref[i]).toLowerCase() === norm.toLowerCase()) {
        return norm + ' - Unreferenced by any unit slice';
      }
    }
    return norm;
  }

  function requestUnitCatalogRefresh(computeHashes) {
    if (!state.modDir) return;
    if (computeHashes) state.unitHashPending = true;
    post({ cmd: 'inspectUnitCatalog', computeHashes: !!computeHashes });
  }

  function applyUnitCatalog(cat, fromHashPass) {
    if (fromHashPass) state.unitHashPending = false;
    var next = (cat && typeof cat === 'object') ? cat : {};
    state.unitCatalog = {
      ok: next.ok !== false,
      buildOk: next.buildOk !== false,
      usedCachedManifest: !!next.usedCachedManifest,
      buildError: next.buildError || '',
      salt: next.salt || state.modSalt || '',
      unitCount: typeof next.unitCount === 'number' ? next.unitCount : (Array.isArray(next.units) ? next.units.length : 0),
      unreferencedCount: typeof next.unreferencedCount === 'number' ? next.unreferencedCount : (Array.isArray(next.unreferencedFiles) ? next.unreferencedFiles.length : 0),
      units: Array.isArray(next.units) ? next.units : [],
      unreferencedFiles: Array.isArray(next.unreferencedFiles) ? next.unreferencedFiles : [],
      fileReasons: (next.fileReasons && typeof next.fileReasons === 'object') ? next.fileReasons : {}
    };

    /* Refresh metadata & hashes on any currently open unit: tabs (including draft -> built root upgrades) */
    for (var i = 0; i < state.openTabs.length; i++) {
      var t = state.openTabs[i];
      if (t.kind !== 'unit') continue;
      var u = findUnitByRoot(t.unitRoot) || (t.primaryFile ? findUnitByPrimaryFile(t.primaryFile) : null);
      if (!u) continue;
      var nextTabId = 'unit:' + String(u.root || u.id || t.unitRoot).toLowerCase();
      if (t.id !== nextTabId && !findExactTab(nextTabId)) {
        if (state.activeTabId === t.id) state.activeTabId = nextTabId;
        t.id = nextTabId;
      }
      t.unitRoot = u.root || t.unitRoot;
      t.title = u.title || t.title;
      t.unitKind = u.kind || t.unitKind;
      t.unitGroup = u.group || t.unitGroup;
      t.primaryFile = normalizeTreePath(u.primaryFile || t.primaryFile);
      t.modelFile = normalizeTreePath(u.modelFile || t.modelFile);
      t.members = Array.isArray(u.members) ? u.members.slice() : t.members;
      t.fileCount = u.fileCount || t.members.length;
      t.compiledCount = u.compiledCount || t.fileCount;
      t.byteSize = u.byteSize || t.byteSize;
      if (u.hash) {
        t.hash = u.hash;
        t.pointerCount = u.pointerCount || 0;
      }
    }

    renderAssetsTree();
    renderProjectTree();
    renderDocTabstrip();
    renderUnitMemberBar();
    if (state.activeSubTab === 'closure') {
      renderUnitClosurePane();
    }
    var act = getActiveTab();
    if (act && act.domain === 'manifest' && act.viewMode === 'visual') {
      renderModOverviewStage(act);
    }
  }

  function normalizeTreePath(p) {
    return String(p || '').replace(/\\/g, '/').replace(/^\/+/, '');
  }

  function cmpNameCi(a, b) {
    var la = a.toLowerCase();
    var lb = b.toLowerCase();
    if (la < lb) return -1;
    if (la > lb) return 1;
    return a < b ? -1 : (a > b ? 1 : 0);
  }

  function buildProjectTree(list) {
    var root = { name: '', path: '', folders: [], folderMap: Object.create(null), files: [], totalFiles: 0 };
    for (var i = 0; i < list.length; i++) {
      var f = list[i];
      var rel = normalizeTreePath(f.path);
      if (!rel) continue;
      var parts = rel.split('/').filter(Boolean);
      if (!parts.length) continue;
      var cur = root;
      for (var d = 0; d < parts.length - 1; d++) {
        var seg = parts[d];
        var next = cur.folderMap[seg];
        if (!next) {
          var nextPath = cur.path ? (cur.path + '/' + seg) : seg;
          next = { name: seg, path: nextPath, folders: [], folderMap: Object.create(null), files: [], totalFiles: 0 };
          cur.folderMap[seg] = next;
          cur.folders.push(next);
        }
        cur = next;
      }
      cur.files.push({ file: f, name: parts[parts.length - 1] });
    }
    function finalizeNode(node) {
      node.folders.sort(function (a, b) { return cmpNameCi(a.name, b.name); });
      node.files.sort(function (a, b) { return cmpNameCi(a.name, b.name); });
      var total = node.files.length;
      for (var k = 0; k < node.folders.length; k++) {
        total += finalizeNode(node.folders[k]);
      }
      node.totalFiles = total;
      return total;
    }
    finalizeNode(root);
    return root;
  }

  function groupFilesByDir(list) {
    var rootFiles = [];
    var groups = Object.create(null);
    var order = [];
    for (var i = 0; i < list.length; i++) {
      var f = list[i];
      var rel = normalizeTreePath(f.path);
      var slash = rel.lastIndexOf('/');
      if (slash < 0) {
        rootFiles.push({ file: f, name: rel });
      } else {
        var dirPath = rel.slice(0, slash);
        var leaf = rel.slice(slash + 1);
        if (!groups[dirPath]) {
          groups[dirPath] = [];
          order.push(dirPath);
        }
        groups[dirPath].push({ file: f, name: leaf });
      }
    }
    rootFiles.sort(function (a, b) { return cmpNameCi(a.name, b.name); });
    order.sort(cmpNameCi);
    for (var gi = 0; gi < order.length; gi++) {
      groups[order[gi]].sort(function (a, b) { return cmpNameCi(a.name, b.name); });
    }
    return { rootFiles: rootFiles, groups: groups, order: order };
  }

  function buildFolderHead(name, count, isOpen) {
    var head = document.createElement('div');
    head.className = 'pf-folder-head';
    head.innerHTML =
      '<span class="pf-caret"><svg class="ui-icon"><use href="#icon-chevron-down"></use></svg></span>' +
      '<span class="tree-icon"><svg class="ui-icon"><use href="' + (isOpen ? '#icon-folder-open' : '#icon-folder') + '"></use></svg></span>' +
      '<span class="pf-fname">' + escapeHtml(name) + '</span>' +
      '<span class="pf-fcount">' + count + '</span>';
    return head;
  }

  function buildFileRow(file, leafName) {
    var vis = ws.fileVisual(file.path, file.category);
    var tip = fileReasonTooltip(file.path);
    var row = document.createElement('div');
    row.className = 'pf-item' + (file.path === state.openRelPath ? ' selected' : '');
    row.setAttribute('data-rel-path', file.path);
    row.innerHTML =
      '<span class="tree-icon df-ticon tone-' + vis.tone + '">' + ws.iconSvg(vis.icon) + '</span>' +
      '<span class="pf-label" title="' + escapeHtml(tip) + '">' + escapeHtml(leafName) + '</span>';
    row.addEventListener('click', (function (relPath) {
      return function () { openProjectFile(relPath, true); };
    })(file.path));
    return row;
  }

  function buildAssetTile(relPath, label, visual, selected, onOpen) {
    var tile = document.createElement('button');
    tile.type = 'button';
    tile.className = 'df-asset-tile' + (selected ? ' selected' : '');
    tile.title = relPath;
    tile.setAttribute('data-rel-path', relPath);
    tile.innerHTML =
      '<span class="df-tile-icon tone-' + visual.tone + '">' + ws.iconSvg(visual.icon) + '</span>' +
      '<span class="df-tile-label">' + escapeHtml(label) + '</span>';
    tile.addEventListener('click', onOpen);
    return tile;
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
      host.innerHTML = '<div class="list-empty">' + (state.modDir ? 'No matching files in mod.' : 'Open or create a mod workspace.') + '</div>';
      return;
    }

    var gridMode = (state.explorerMode === 'grid');
    host.innerHTML = '';

    if (gridMode) {
      var byDir = groupFilesByDir(filtered);
      if (byDir.rootFiles.length) {
        var rGrid = document.createElement('div');
        rGrid.className = 'df-asset-grid';
        for (var ri = 0; ri < byDir.rootFiles.length; ri++) {
          var rf = byDir.rootFiles[ri];
          rGrid.appendChild(buildAssetTile(rf.file.path, rf.name, ws.fileVisual(rf.file.path, rf.file.category),
            rf.file.path === state.openRelPath, (function (rp) { return function () { openProjectFile(rp); }; })(rf.file.path)));
        }
        host.appendChild(rGrid);
      }
      for (var gi = 0; gi < byDir.order.length; gi++) {
        var g = byDir.order[gi];
        var items = byDir.groups[g];
        var gh = document.createElement('div');
        gh.className = 'df-grid-group-head';
        gh.innerHTML = ws.toneIcon('folder', 'muted') + '<span>' + escapeHtml(g) + '</span><span class="pf-fcount">' + items.length + '</span>';
        var grid = document.createElement('div');
        grid.className = 'df-asset-grid';
        for (var ti = 0; ti < items.length; ti++) {
          var tf = items[ti];
          grid.appendChild(buildAssetTile(tf.file.path, tf.name, ws.fileVisual(tf.file.path, tf.file.category),
            tf.file.path === state.openRelPath, (function (rp) { return function () { openProjectFile(rp); }; })(tf.file.path)));
        }
        host.appendChild(gh);
        host.appendChild(grid);
      }
      return;
    }

    var tree = buildProjectTree(filtered);

    function renderFolderNode(node) {
      var isOpen = !!q || !!state.expandedFolders[node.path];
      var folderDiv = document.createElement('div');
      folderDiv.className = 'pf-folder' + (isOpen ? ' pf-open' : '');
      folderDiv.setAttribute('data-folder-path', node.path);
      var head = buildFolderHead(node.name, node.totalFiles, isOpen);
      head.addEventListener('click', (function (fd, hd, fpath) {
        return function () {
          var nowOpen = fd.classList.toggle('pf-open');
          if (nowOpen) state.expandedFolders[fpath] = true;
          else delete state.expandedFolders[fpath];
          var use = hd.querySelector('.tree-icon use');
          if (use) use.setAttribute('href', nowOpen ? '#icon-folder-open' : '#icon-folder');
        };
      })(folderDiv, head, node.path));

      var body = document.createElement('div');
      body.className = 'pf-folder-body';
      for (var ci = 0; ci < node.folders.length; ci++) {
        body.appendChild(renderFolderNode(node.folders[ci]));
      }
      for (var fi = 0; fi < node.files.length; fi++) {
        body.appendChild(buildFileRow(node.files[fi].file, node.files[fi].name));
      }

      folderDiv.appendChild(head);
      folderDiv.appendChild(body);
      return folderDiv;
    }

    for (var di = 0; di < tree.folders.length; di++) {
      host.appendChild(renderFolderNode(tree.folders[di]));
    }
    for (var rfi = 0; rfi < tree.files.length; rfi++) {
      host.appendChild(buildFileRow(tree.files[rfi].file, tree.files[rfi].name));
    }
  }

  function renderAssetsTree() {
    var host = byId('assetsTree');
    var badge = byId('unitAssetCount');
    var notice = byId('assetsBuildNotice');
    var units = (state.unitCatalog && Array.isArray(state.unitCatalog.units)) ? state.unitCatalog.units : [];
    var unref = (state.unitCatalog && Array.isArray(state.unitCatalog.unreferencedFiles)) ? state.unitCatalog.unreferencedFiles : [];
    if (badge) badge.textContent = String(units.length);
    if (notice) {
      if (state.modDir && state.unitCatalog && state.unitCatalog.buildOk === false) {
        notice.hidden = false;
        notice.textContent = 'Draft view - fix syntax errors to trace full unit closures.';
      } else {
        notice.hidden = true;
        notice.textContent = '';
      }
    }
    if (!host) return;

    if (!state.modDir) {
      host.innerHTML = '<div class="list-empty">Open or create a mod workspace.</div>';
      return;
    }

    var q = state.searchFilter.toLowerCase();
    var filteredUnits = units.filter(function (u) {
      if (!q) return true;
      if (String(u.title || '').toLowerCase().indexOf(q) !== -1) return true;
      if (String(u.root || '').toLowerCase().indexOf(q) !== -1) return true;
      if (String(u.primaryFile || '').toLowerCase().indexOf(q) !== -1) return true;
      var mems = Array.isArray(u.members) ? u.members : [];
      for (var mi = 0; mi < mems.length; mi++) {
        if (String(mems[mi].path || '').toLowerCase().indexOf(q) !== -1) return true;
      }
      return false;
    });
    var filteredUnref = unref.filter(function (p) {
      return !q || String(p || '').toLowerCase().indexOf(q) !== -1;
    });

    if (!filteredUnits.length && !filteredUnref.length) {
      host.innerHTML = '<div class="list-empty">' +
        (units.length === 0
          ? 'No unit assets in this mod yet. Click + to add an actor, weapon, HUD, or room.'
          : 'No matching assets in mod.') +
        '</div>';
      return;
    }

    host.innerHTML = '';
    var actTab = getActiveTab();
    var activeUnitRootLow = (actTab && actTab.kind === 'unit') ? String(actTab.unitRoot || '').toLowerCase() : '';
    var gridMode = (state.explorerMode === 'grid');

    var byGroup = Object.create(null);
    for (var ui = 0; ui < filteredUnits.length; ui++) {
      var u = filteredUnits[ui];
      var rawG = (u.group === 'enemies') ? 'demons' : u.group;
      var gk = UNIT_GROUP_META[rawG] ? rawG : 'props';
      if (!byGroup[gk]) byGroup[gk] = [];
      byGroup[gk].push(u);
    }

    for (var gi = 0; gi < UNIT_GROUP_ORDER.length; gi++) {
      var gKey = UNIT_GROUP_ORDER[gi];
      var gList = byGroup[gKey];
      if (!gList || !gList.length) continue;
      var gMeta = UNIT_GROUP_META[gKey];

      if (gridMode) {
        var gh = document.createElement('div');
        gh.className = 'df-grid-group-head';
        gh.innerHTML = ws.toneIcon(gMeta.icon, gMeta.tone) + '<span>' + escapeHtml(gMeta.label) + '</span><span class="pf-fcount">' + gList.length + '</span>';
        var grid = document.createElement('div');
        grid.className = 'df-asset-grid';
        for (var gti = 0; gti < gList.length; gti++) {
          var gu = gList[gti];
          var gVis = unitVisual(gu);
          var gSel = (String(gu.root || '').toLowerCase() === activeUnitRootLow);
          grid.appendChild(buildAssetTile(gu.primaryFile || gu.root, gu.title, gVis, gSel, (function (unitObj) {
            return function () { openUnitAssetTab(unitObj); };
          })(gu)));
        }
        host.appendChild(gh);
        host.appendChild(grid);
        continue;
      }

      var isCollapsed = !q && !!state.collapsedAssetGroups[gKey];
      var grpDiv = document.createElement('div');
      grpDiv.className = 'df-unit-group' + (isCollapsed ? ' collapsed' : '');
      grpDiv.setAttribute('data-unit-group', gKey);

      var headDiv = document.createElement('div');
      headDiv.className = 'df-unit-group-head';
      headDiv.innerHTML =
        '<span class="df-unit-group-caret"><svg class="ui-icon"><use href="#icon-chevron-down"></use></svg></span>' +
        ws.toneIcon(gMeta.icon, gMeta.tone) +
        '<span class="df-unit-group-title">' + escapeHtml(gMeta.label) + '</span>' +
        '<span class="pf-fcount">' + gList.length + '</span>';
      headDiv.addEventListener('click', (function (gd, key) {
        return function () {
          var col = gd.classList.toggle('collapsed');
          if (col) state.collapsedAssetGroups[key] = true;
          else delete state.collapsedAssetGroups[key];
        };
      })(grpDiv, gKey));

      var bodyDiv = document.createElement('div');
      bodyDiv.className = 'df-unit-group-body';

      for (var li = 0; li < gList.length; li++) {
        var unit = gList[li];
        var uRootLow = String(unit.root || '').toLowerCase();
        var mems = Array.isArray(unit.members) ? unit.members : [];
        var isExpanded = !!state.expandedUnits[uRootLow] || (!!q && mems.some(function (m) {
          return String(m.path || '').toLowerCase().indexOf(q) !== -1 && String(unit.title || '').toLowerCase().indexOf(q) === -1;
        }));
        var isSelected = (uRootLow === activeUnitRootLow);
        var uVis = unitVisual(unit);
        var fCount = unit.fileCount || mems.length || 1;

        var entryDiv = document.createElement('div');
        entryDiv.className = 'df-unit-entry' + (isExpanded ? ' expanded' : '');
        entryDiv.setAttribute('data-unit-root', unit.root);

        var rowDiv = document.createElement('div');
        rowDiv.className = 'df-unit-row' + (isSelected ? ' selected' : '');
        rowDiv.title = unit.title + ' (' + humanUnitKind(unit.kind) + ' - ' + unit.root + ')';

        if (mems.length > 0) {
          var caretBtn = document.createElement('button');
          caretBtn.type = 'button';
          caretBtn.className = 'df-unit-caret';
          caretBtn.setAttribute('aria-label', 'Toggle slice files for ' + unit.title);
          caretBtn.innerHTML = '<svg class="ui-icon"><use href="#icon-chevron-right"></use></svg>';
          caretBtn.addEventListener('click', (function (ed, rLow) {
            return function (ev) {
              ev.stopPropagation();
              var exp = ed.classList.toggle('expanded');
              if (exp) state.expandedUnits[rLow] = true;
              else delete state.expandedUnits[rLow];
            };
          })(entryDiv, uRootLow));
          rowDiv.appendChild(caretBtn);
        } else {
          var sp = document.createElement('span');
          sp.className = 'df-unit-caret-spacer';
          rowDiv.appendChild(sp);
        }

        var iconSpan = document.createElement('span');
        iconSpan.className = 'tree-icon df-ticon tone-' + uVis.tone;
        iconSpan.innerHTML = ws.iconSvg(uVis.icon);
        rowDiv.appendChild(iconSpan);

        var titleSpan = document.createElement('span');
        titleSpan.className = 'df-unit-title';
        titleSpan.textContent = unit.title || unit.root;
        rowDiv.appendChild(titleSpan);

        var metaSpan = document.createElement('span');
        metaSpan.className = 'df-unit-meta';
        metaSpan.textContent = fCount + (fCount === 1 ? ' file' : ' files');
        rowDiv.appendChild(metaSpan);

        rowDiv.addEventListener('click', (function (unitObj) {
          return function () { openUnitAssetTab(unitObj); };
        })(unit));
        entryDiv.appendChild(rowDiv);

        if (mems.length > 0) {
          var memListDiv = document.createElement('div');
          memListDiv.className = 'df-unit-members';
          var cap = Math.min(mems.length, 40);
          for (var mi = 0; mi < cap; mi++) {
            var m = mems[mi];
            var mv = ws.fileVisual(m.path, '');
            var mLeaf = m.path.slice(m.path.lastIndexOf('/') + 1);
            var mActive = isSelected && normalizeTreePath(state.openRelPath).toLowerCase() === normalizeTreePath(m.path).toLowerCase();
            var mDiv = document.createElement('div');
            mDiv.className = 'df-unit-member-item' + (mActive ? ' active' : '');
            mDiv.setAttribute('data-member-path', m.path);
            mDiv.title = m.path + (m.via ? (' (via ' + m.via + ')') : '');
            mDiv.innerHTML =
              '<span class="tree-icon df-ticon tone-' + mv.tone + '">' + ws.iconSvg(mv.icon) + '</span>' +
              '<span class="df-unit-member-leaf">' + escapeHtml(mLeaf) + '</span>' +
              '<span class="df-unit-member-role">' + escapeHtml(humanMemberRole(m.role)) + '</span>';
            mDiv.addEventListener('click', (function (unitObj, mPath) {
              return function () { openUnitAssetTab(unitObj, mPath); };
            })(unit, m.path));
            memListDiv.appendChild(mDiv);
          }
          entryDiv.appendChild(memListDiv);
        }

        bodyDiv.appendChild(entryDiv);
      }

      grpDiv.appendChild(headDiv);
      grpDiv.appendChild(bodyDiv);
      host.appendChild(grpDiv);
    }

    if (filteredUnref.length > 0 && !gridMode) {
      var uCol = !q && !!state.collapsedAssetGroups.__unref__;
      var uGrp = document.createElement('div');
      uGrp.className = 'df-unit-group' + (uCol ? ' collapsed' : '');
      uGrp.setAttribute('data-unit-group', 'unreferenced');
      var uHead = document.createElement('div');
      uHead.className = 'df-unit-group-head';
      uHead.innerHTML =
        '<span class="df-unit-group-caret"><svg class="ui-icon"><use href="#icon-chevron-down"></use></svg></span>' +
        ws.toneIcon('circle-info', 'muted') +
        '<span class="df-unit-group-title">Unreferenced Files</span>' +
        '<span class="pf-fcount">' + filteredUnref.length + '</span>';
      uHead.addEventListener('click', function () {
        var col = uGrp.classList.toggle('collapsed');
        if (col) state.collapsedAssetGroups.__unref__ = true;
        else delete state.collapsedAssetGroups.__unref__;
      });
      var uBody = document.createElement('div');
      uBody.className = 'df-unit-group-body';
      for (var oi = 0; oi < filteredUnref.length; oi++) {
        var op = filteredUnref[oi];
        var oLeaf = op.slice(op.lastIndexOf('/') + 1);
        uBody.appendChild(buildFileRow({ path: op, category: '' }, oLeaf));
      }
      uGrp.appendChild(uHead);
      uGrp.appendChild(uBody);
      host.appendChild(uGrp);
    }
  }

  function setExplorerMode(mode) {
    state.explorerMode = (mode === 'grid') ? 'grid' : 'tree';
    var tb = byId('btnExplorerTree');
    var gb = byId('btnExplorerGrid');
    if (tb) { tb.classList.toggle('active', state.explorerMode === 'tree'); tb.setAttribute('aria-pressed', state.explorerMode === 'tree' ? 'true' : 'false'); }
    if (gb) { gb.classList.toggle('active', state.explorerMode === 'grid'); gb.setAttribute('aria-pressed', state.explorerMode === 'grid' ? 'true' : 'false'); }
    renderAssetsTree();
    renderProjectTree();
  }

  function setLeftTab(which) {
    var next = (which === 'project') ? 'project' : 'assets';
    state.leftTab = next;
    if (byId('tabLeftAssets')) {
      byId('tabLeftAssets').classList.toggle('active', next === 'assets');
      byId('tabLeftAssets').setAttribute('aria-selected', next === 'assets' ? 'true' : 'false');
    }
    if (byId('tabLeftProject')) {
      byId('tabLeftProject').classList.toggle('active', next === 'project');
      byId('tabLeftProject').setAttribute('aria-selected', next === 'project' ? 'true' : 'false');
    }
    if (byId('leftSearchInput')) {
      byId('leftSearchInput').placeholder = next === 'project' ? 'Filter files...' : 'Filter assets...';
    }
    if (byId('assetsTreePane')) byId('assetsTreePane').hidden = (next !== 'assets');
    if (byId('projectTreePane')) byId('projectTreePane').hidden = (next !== 'project');
    if (next === 'assets') {
      renderAssetsTree();
    } else {
      renderProjectTree();
    }
  }

  /* -------------------------------------------------------------------------
   * Right Dock Header: clickable breadcrumbs + Visual | Code | Properties | Slice Closure
   * ------------------------------------------------------------------------- */
  function renderBreadcrumb() {
    var host = byId('editorBreadcrumb');
    if (!host) return;
    var act = getActiveTab();
    var parts = [];
    parts.push({
      label: state.modDir ? (state.modName || 'Untitled Mod') : 'No Mod Open',
      icon: 'package', tone: 'gold', action: 'mod', title: state.modDir || 'Open a mod workspace'
    });
    if (act && act.kind === 'unit') {
      var uv = unitVisual({ root: act.unitRoot, group: act.unitGroup, domain: act.domain });
      var onClosure = (state.activeSubTab === 'closure');
      parts.push({
        label: act.title || act.unitRoot,
        icon: uv.icon,
        tone: uv.tone,
        action: 'unit',
        title: humanUnitKind(act.unitKind) + ' (' + act.unitRoot + ')',
        current: onClosure && !state.openRelPath
      });
    }
    if (state.activeSubTab === 'closure' && act && act.kind === 'unit') {
      parts.push({ label: 'Slice Closure', icon: 'layers', tone: 'blue', action: 'none', current: true });
    } else if (state.activeSubTab === 'visual' && state.activeDomain !== 'scene') {
      var dv = DOMAIN_VISUALS[state.activeDomain] || { icon: 'layers', tone: 'muted' };
      parts.push({ label: DOMAIN_TITLES[state.activeDomain] || 'Visual', icon: dv.icon, tone: dv.tone, action: 'domain', current: true });
    } else if (state.activeSubTab === 'logic') {
      var vStats = vscript ? vscript.getStats() : null;
      var lTitle = vStats && vStats.mode === 'fsm' ? 'AI State Machine' : 'Visual Logic Graph';
      var lIcon = vStats && vStats.mode === 'fsm' ? 'brain' : 'workflow';
      var lTone = vStats && vStats.mode === 'fsm' ? 'rust' : 'gold';
      parts.push({ label: lTitle, icon: lIcon, tone: lTone, action: 'none', current: true });
    } else if (state.activeSubTab === 'timeline') {
      parts.push({ label: 'Frame & Curve Timeline', icon: 'clock', tone: 'teal', action: 'none', current: true });
    } else if (state.openRelPath) {
      var segs = state.openRelPath.split('/');
      for (var i = 0; i < segs.length - 1; i++) {
        parts.push({ label: segs[i], icon: 'folder', tone: 'muted', action: 'folder', path: segs.slice(0, i + 1).join('/') });
      }
      var fv = ws.fileVisual(state.openRelPath, state.openCategory);
      parts.push({ label: segs[segs.length - 1], icon: fv.icon, tone: fv.tone, action: 'file', current: true, isFile: true, title: state.openRelPath });
    } else {
      parts.push({ label: 'No file selected', action: 'none', current: true });
    }
    state.crumbParts = parts;
    var html = '';
    for (var p = 0; p < parts.length; p++) {
      var c = parts[p];
      if (p > 0) html += '<svg class="ui-icon df-crumb-sep" aria-hidden="true"><use href="#icon-chevron-right"></use></svg>';
      html += '<button type="button" class="df-crumb' + (c.current ? ' current' : '') + (c.isFile ? ' is-file' : '') +
        '" data-crumb="' + p + '" title="' + escapeHtml(c.title || c.path || c.label) + '"' + (c.current ? ' aria-current="page"' : '') + '>' +
        (c.icon ? ws.toneIcon(c.icon, c.tone) : '') + '<span>' + escapeHtml(c.label) + '</span></button>';
    }
    host.innerHTML = html;
  }

  function onBreadcrumbClick(idx) {
    var c = state.crumbParts[idx];
    if (!c) return;
    if (c.action === 'mod') {
      modals.openOpenModModal();
    } else if (c.action === 'unit') {
      switchSubTab(state.activeSubTab === 'closure' ? 'code' : 'closure');
    } else if (c.action === 'folder') {
      layout.setExplorerVisible(true);
      setLeftTab('project');
      var si = byId('leftSearchInput');
      if (si) {
        si.value = c.path + '/';
        state.searchFilter = si.value;
        renderProjectTree();
        si.focus();
      }
    } else if (c.action === 'file') {
      switchSubTab('code');
    }
  }

  function timelineRelevant() {
    if (state.activeDomain === 'md6' || state.activeDomain === 'weapons') return true;
    var p = String(state.openRelPath || '').toLowerCase();
    if (!p) return false;
    return /\.(bmd6anim|bmd6model|md6\.decl|timeline\.json)$/.test(p) ||
           p.indexOf('entities/ai/') >= 0 ||
           p.indexOf('entities/weapons/') >= 0 ||
           p.indexOf('meshes/') >= 0 ||
           p.indexOf('decls/fx/') >= 0 ||
           p.indexOf('effects/') >= 0 ||
           p.indexOf('syncinteractions/') >= 0;
  }

  function syncEditorHeader() {
    var act = getActiveTab();
    var isUnitTab = !!(act && act.kind === 'unit');
    var tlBtn = byId('subTabTimeline');
    if (tlBtn) {
      var showTl = timelineRelevant();
      tlBtn.hidden = !showTl;
      if (!showTl && state.activeSubTab === 'timeline') {
        state.activeSubTab = 'code';
      }
    }
    var clBtn = byId('subTabClosure');
    var clBadge = byId('unitClosureCountBadge');
    if (clBtn) {
      clBtn.hidden = !isUnitTab;
      if (clBadge && isUnitTab) {
        var mLen = Array.isArray(act.members) ? act.members.length : 0;
        clBadge.textContent = String(act.fileCount || mLen);
      }
      if (!isUnitTab && state.activeSubTab === 'closure') {
        state.activeSubTab = 'code';
      }
    }
    renderUnitMemberBar();
    renderBreadcrumb();
    var saveBtn = byId('btnSaveFile');
    if (saveBtn) {
      saveBtn.hidden = (state.activeSubTab !== 'code');
      saveBtn.disabled = !state.openEditable || !state.openRelPath;
    }
    var splitCodeBtn = byId('btnSplitCodeRight');
    if (splitCodeBtn) {
      splitCodeBtn.classList.toggle('active', !!state.secondaryCode.open);
      splitCodeBtn.setAttribute('aria-pressed', state.secondaryCode.open ? 'true' : 'false');
    }
    var menuSplitCode = byId('menuViewSplitCodeRight');
    if (menuSplitCode) {
      menuSplitCode.setAttribute('aria-checked', state.secondaryCode.open ? 'true' : 'false');
    }
  }

  function renderUnitMemberBar() {
    var bar = byId('unitMemberBar');
    var pillsHost = byId('unitMemberPills');
    var selEl = byId('unitMemberSelect');
    var clToggleBtn = byId('btnToggleUnitClosure');
    var act = getActiveTab();
    if (!bar || !pillsHost || !selEl) return;
    if (!act || act.kind !== 'unit') {
      bar.hidden = true;
      pillsHost.innerHTML = '';
      selEl.hidden = true;
      selEl.innerHTML = '';
      return;
    }
    bar.hidden = false;
    var mems = Array.isArray(act.members) ? act.members : [];
    var activeLow = normalizeTreePath(act.relPath || '').toLowerCase();

    var pillMembers = [];
    var seenPill = Object.create(null);
    for (var i = 0; i < mems.length; i++) {
      var m = mems[i];
      var mLow = normalizeTreePath(m.path).toLowerCase();
      if ((m.editable || mLow === activeLow) && pillMembers.length < 7 && !seenPill[mLow]) {
        seenPill[mLow] = true;
        pillMembers.push(m);
      }
    }
    if (activeLow && !seenPill[activeLow]) {
      for (var ai = 0; ai < mems.length; ai++) {
        if (normalizeTreePath(mems[ai].path).toLowerCase() === activeLow) {
          pillMembers.push(mems[ai]);
          break;
        }
      }
    }

    pillsHost.innerHTML = '';
    for (var pi = 0; pi < pillMembers.length; pi++) {
      var pm = pillMembers[pi];
      var pNorm = normalizeTreePath(pm.path);
      var pLow = pNorm.toLowerCase();
      var pLeaf = pNorm.slice(pNorm.lastIndexOf('/') + 1);
      var pVis = ws.fileVisual(pNorm, '');
      var isOn = (pLow === activeLow && state.activeSubTab !== 'closure');
      var mbEntry = act.memberBuffers ? act.memberBuffers[pLow] : null;
      var isDirty = mbEntry ? !!mbEntry.dirty : (pLow === activeLow && !!state.dirty);

      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'df-unit-pill' + (isOn ? ' active' : '');
      btn.setAttribute('role', 'tab');
      btn.setAttribute('aria-selected', isOn ? 'true' : 'false');
      btn.setAttribute('data-unit-member', pNorm);
      btn.title = pNorm + (pm.via ? (' (via ' + pm.via + ')') : ' (' + humanMemberRole(pm.role) + ')');
      btn.innerHTML =
        ws.toneIcon(pVis.icon, pVis.tone) +
        '<span>' + escapeHtml(pLeaf) + '</span>' +
        (isDirty ? '<span class="df-unit-pill-dirty" title="Unsaved changes"></span>' : '');
      btn.addEventListener('click', (function (mPath) {
        return function () {
          var curAct = getActiveTab();
          if (!curAct || curAct.kind !== 'unit') return;
          if (state.activeSubTab === 'closure') switchSubTab('code');
          switchUnitTabMember(curAct, mPath);
        };
      })(pNorm));
      pillsHost.appendChild(btn);
    }

    if (mems.length > pillMembers.length) {
      selEl.hidden = false;
      var optsHtml = '';
      for (var si = 0; si < mems.length; si++) {
        var sm = mems[si];
        var sNorm = normalizeTreePath(sm.path);
        var sSel = (sNorm.toLowerCase() === activeLow) ? ' selected' : '';
        optsHtml += '<option value="' + escapeHtml(sNorm) + '"' + sSel + '>' +
          escapeHtml(sNorm + ' (' + humanMemberRole(sm.role) + ')') + '</option>';
      }
      selEl.innerHTML = optsHtml;
    } else {
      selEl.hidden = true;
      selEl.innerHTML = '';
    }

    if (clToggleBtn) {
      clToggleBtn.classList.toggle('active', state.activeSubTab === 'closure');
    }
  }

  function renderUnitClosurePane() {
    var mount = byId('unitClosureMount');
    if (!mount) return;
    var act = getActiveTab();
    if (!act || act.kind !== 'unit') {
      mount.innerHTML = '<div class="list-empty">Open a unit-slice asset from Assets to inspect its closure.</div>';
      return;
    }
    if (!act.hash && !state.unitHashPending && state.modDir && act.unitKind !== 'draft') {
      requestUnitCatalogRefresh(true);
    }

    var uv = unitVisual({ root: act.unitRoot, group: act.unitGroup, domain: act.domain });
    var mems = Array.isArray(act.members) ? act.members : [];
    var fCount = mems.length || act.fileCount || 0;
    var cCount = act.compiledCount || act.fileCount || fCount;
    var hashText = act.hash
      ? act.hash
      : (act.unitKind === 'draft' ? 'Unbuilt authoring draft (cook or build mod to seal SHA-256)' : 'Computing modunit Format-2 SHA-256 digest...');
    var ptrText = act.hash ? (cCount + ' entries / ' + String(act.pointerCount || 0) + ' refs') : (act.unitKind === 'draft' ? String(cCount) : '...');
    var activeLow = normalizeTreePath(act.relPath || '').toLowerCase();

    var rowsHtml = '';
    for (var i = 0; i < mems.length; i++) {
      var m = mems[i];
      var mNorm = normalizeTreePath(m.path);
      var mVis = ws.fileVisual(mNorm, '');
      var isCur = (mNorm.toLowerCase() === activeLow);
      var reachTxt = (m.sharedUnits && m.sharedUnits > 1) ? ('Shared (' + m.sharedUnits + ' units)') : 'Exclusive';
      var provTxt = (m.role === 'primary') ? 'Unit root' : (m.via ? ('via ' + m.via) : 'Direct closure');
      rowsHtml += '<tr class="df-closure-row' + (isCur ? ' active' : '') + '" data-closure-open="' + escapeHtml(mNorm) + '">' +
        '<td><div class="df-closure-path-cell">' + ws.toneIcon(mVis.icon, mVis.tone) + '<span>' + escapeHtml(mNorm) + '</span></div></td>' +
        '<td>' + escapeHtml(humanMemberRole(m.role)) + '</td>' +
        '<td style="font-variant-numeric:tabular-nums;white-space:nowrap;">' + escapeHtml(formatUnitBytes(m.bytes)) + '</td>' +
        '<td style="white-space:nowrap;">' + escapeHtml(reachTxt) + '</td>' +
        '<td><span class="df-closure-via">' + escapeHtml(provTxt) + '</span></td>' +
      '</tr>';
    }
    if (!rowsHtml) {
      rowsHtml = '<tr><td colspan="5"><span class="st-note">No local mod files reached by this unit slice.</span></td></tr>';
    }

    mount.innerHTML =
      '<div class="df-closure-summary">' +
        '<div class="df-closure-head-row">' +
          '<div class="df-closure-title-wrap">' +
            ws.toneIcon(uv.icon, uv.tone) +
            '<h3 class="df-closure-title">' + escapeHtml(act.title || act.unitRoot) + '</h3>' +
          '</div>' +
          '<span class="df-closure-root">' + escapeHtml(act.unitRoot) + '</span>' +
        '</div>' +
        '<div class="df-closure-kv-grid">' +
          '<div class="df-closure-kv"><span class="df-closure-kv-lbl">Unit Kind</span><span class="df-closure-kv-val">' + escapeHtml(humanUnitKind(act.unitKind)) + '</span></div>' +
          '<div class="df-closure-kv"><span class="df-closure-kv-lbl">Mod Files</span><span class="df-closure-kv-val">' + escapeHtml(String(fCount)) + '</span></div>' +
          '<div class="df-closure-kv"><span class="df-closure-kv-lbl">Payload Size</span><span class="df-closure-kv-val">' + escapeHtml(formatUnitBytes(act.byteSize)) + '</span></div>' +
          '<div class="df-closure-kv"><span class="df-closure-kv-lbl">Compiled Slice</span><span class="df-closure-kv-val">' + escapeHtml(ptrText) + '</span></div>' +
        '</div>' +
        '<div class="df-closure-hash-line">' +
          '<span>Unit SHA-256:</span>' +
          '<code class="df-closure-hash-code" id="unitClosureHashCode">' + escapeHtml(hashText) + '</code>' +
        '</div>' +
      '</div>' +
      '<table class="df-closure-table">' +
        '<thead><tr><th>Member File</th><th>Role</th><th>Size</th><th>Reach</th><th>Provenance</th></tr></thead>' +
        '<tbody>' + rowsHtml + '</tbody>' +
      '</table>';

    var trs = mount.querySelectorAll('[data-closure-open]');
    for (var ti = 0; ti < trs.length; ti++) {
      trs[ti].addEventListener('click', function () {
        var mp = this.getAttribute('data-closure-open');
        var cur = getActiveTab();
        if (cur && cur.kind === 'unit' && mp) {
          switchSubTab('code');
          switchUnitTabMember(cur, mp);
        }
      });
    }
  }

  function switchSubTab(subTab, preserveVisualInspector) {
    var act = getActiveTab();
    var allowed = { visual: 1, logic: 1, timeline: 1, code: 1, properties: 1, closure: (act && act.kind === 'unit') ? 1 : 0 };
    var target = allowed[subTab] ? subTab : 'code';
    var prev = state.activeSubTab;
    state.activeSubTab = target;

    if (prev === 'code' && target !== 'code' && codeIntel) codeIntel.dismissOverlays();
    if (prev === 'logic' && target !== 'logic' && vscript) vscript.deactivate();
    if (prev === 'timeline' && target !== 'timeline' && timeline) timeline.deactivate();
    if (prev === 'visual' && target !== 'visual' && window.DoomforgeViewport &&
        typeof window.DoomforgeViewport.setComposerOverlay === 'function') {
      window.DoomforgeViewport.setComposerOverlay('none', null);
    }
    if ((target === 'code' || target === 'visual' || target === 'closure') && !preserveVisualInspector) {
      state.visualInspector = null;
      syncInspectorBadge();
    }

    var tabMap = [
      ['subTabVisual',   'paneVisual',   'visual'],
      ['subTabLogic',    'paneLogic',    'logic'],
      ['subTabTimeline', 'paneTimeline', 'timeline'],
      ['subTabCode',     'paneCode',     'code'],
      ['subTabProps',    'paneProps',    'properties'],
      ['subTabClosure',  'paneClosure',  'closure']
    ];
    for (var i = 0; i < tabMap.length; i++) {
      var btn = byId(tabMap[i][0]);
      var pane = byId(tabMap[i][1]);
      var on = (tabMap[i][2] === target);
      if (btn) {
        btn.classList.toggle('active', on);
        btn.setAttribute('aria-selected', on ? 'true' : 'false');
      }
      if (pane) pane.hidden = !on;
    }

    syncEditorHeader();
    if (target === 'visual') {
      mountActiveWorkbench();
    } else if (target === 'logic' && vscript) {
      vscript.activate();
    } else if (target === 'timeline' && timeline) {
      timeline.activate();
    } else if (target === 'properties') {
      renderPropertyGridNow();
    } else if (target === 'closure') {
      renderUnitClosurePane();
    } else if (target === 'code' && codeIntel) {
      codeIntel.refresh();
    }
  }

  /* -------------------------------------------------------------------------
   * Viewport-Virtualized Smart Code Editor & CST Typed Property Inspector
   * ------------------------------------------------------------------------- */
  function syncEditorHighlightAndGutter(stockMetaOpt) {
    var ta = byId('codeTextarea');
    if (codeIntel) {
      codeIntel.setDocument(state.openRelPath, ta ? ta.value : state.savedContent, {
        category: state.openCategory,
        editable: state.openEditable,
        stockMeta: stockMetaOpt || null
      });
      if (state.lastVerify && Array.isArray(state.lastVerify.diagnostics)) {
        codeIntel.setVerifyDiagnostics(state.lastVerify.diagnostics);
      }
      return;
    }
    var pre = byId('codeHighlight');
    var gut = byId('codeGutter');
    if (!ta || !pre || !gut) return;
    pre.innerHTML = escapeHtml(ta.value || '') + '\n';
  }

  function setDirtyState(isDirty) {
    state.dirty = !!isDirty;
    var act = getActiveTab();
    if (act) {
      if (act.kind === 'unit') {
        var mLow = normalizeTreePath(act.relPath || '').toLowerCase();
        if (mLow && act.memberBuffers && act.memberBuffers[mLow]) {
          act.memberBuffers[mLow].dirty = state.dirty;
        }
        act.dirty = state.dirty || anyUnitMemberDirty(act);
        renderUnitMemberBar();
      } else if (act.editable) {
        act.dirty = state.dirty;
      }
      renderDocTabstrip();
    }
    var dot = byId('editorDirtyDot');
    var saveBtn = byId('btnSaveFile');
    if (dot) dot.hidden = !state.dirty;
    if (saveBtn) saveBtn.disabled = !state.openEditable || !state.openRelPath;
  }

  /* -------------------------------------------------------------------------
   * Two-Column Property Grid (CST comment-preserving edits)
   * ------------------------------------------------------------------------- */
  function syncInspectorBadge() {
    var badge = byId('cstFieldCountBadge');
    if (!badge) return;
    var count = state.visualInspector ? (state.visualInspector.fields || []).length : state.cstFields.length;
    badge.textContent = String(count);
    badge.hidden = (count === 0);
  }

  function mountCstTypedInspector(fields) {
    state.cstFields = Array.isArray(fields) ? fields : [];
    syncInspectorBadge();
    if (state.openRelPath && !state.propBaseline[state.openRelPath] && state.cstFields.length > 0) {
      var base = {};
      for (var i = 0; i < state.cstFields.length; i++) base[state.cstFields[i].key] = state.cstFields[i].value;
      state.propBaseline[state.openRelPath] = base;
    }
    renderPropertyGridNow();
  }

  function renderPropertyGridNow() {
    var host = byId('cstInspectorHost');
    if (!host) return;
    var disc = byId('cstCustomPatchDisclosure');
    if (state.visualInspector) {
      if (disc) disc.hidden = true;
      var vi = state.visualInspector;
      state.propGridStats = ws.renderPropertyGrid(host, {
        fields: vi.fields || [],
        categories: vi.categories,
        filter: state.propFilter,
        modifiedOnly: state.propModifiedOnly,
        collapsed: state.propCollapsed,
        emptyText: 'Select a visual node, state, or timeline event to inspect its parameters.',
        onCommit: function (key, value) {
          if (vi.onCommit) vi.onCommit(key, value);
        },
        onToggleCategory: function (cat, isCollapsed) {
          state.propCollapsed[cat] = isCollapsed;
        },
        onJump: jumpToReferencedPath
      });
      if (state.openRelPath && state.cstFields.length > 0) {
        var ctxBar = document.createElement('div');
        ctxBar.className = 'df-pg-ctx-bar';
        ctxBar.innerHTML = ws.toneIcon(vi.icon || 'sliders', vi.tone || 'gold') +
          '<span class="df-pg-ctx-title">' + escapeHtml(vi.title || 'Visual selection') + '</span>' +
          '<button type="button" class="btn st-btn small" id="btnShowFileProps">File Properties</button>';
        host.insertBefore(ctxBar, host.firstChild);
        var backBtn = byId('btnShowFileProps');
        if (backBtn) {
          backBtn.addEventListener('click', function () {
            state.visualInspector = null;
            syncInspectorBadge();
            renderPropertyGridNow();
          });
        }
      }
      return;
    }
    if (disc) disc.hidden = false;
    state.propGridStats = ws.renderPropertyGrid(host, {
      fields: state.cstFields,
      baseline: state.propBaseline[state.openRelPath] || {},
      filter: state.propFilter,
      modifiedOnly: state.propModifiedOnly,
      collapsed: state.propCollapsed,
      emptyText: state.openRelPath
        ? 'This file has no structured properties. Use the Code tab to edit it.'
        : 'Open a .decl or .json file to edit its properties.',
      onCommit: function (key, value) {
        if (!state.openRelPath) return;
        post({ cmd: 'cstSetKey', relPath: state.openRelPath, keyPath: key, value: value });
      },
      onToggleCategory: function (cat, isCollapsed) {
        state.propCollapsed[cat] = isCollapsed;
      },
      onJump: jumpToReferencedPath
    });
  }

  function jumpToReferencedPath(raw) {
    var p = String(raw || '').replace(/^"|"$/g, '').replace(/\\/g, '/').trim();
    if (!p) return;
    var lower = p.toLowerCase();
    var hit = null;
    for (var i = 0; i < state.files.length; i++) {
      var fp = state.files[i].path.toLowerCase();
      if (fp === lower || fp.slice(-(lower.length + 1)) === '/' + lower ||
          fp.replace(/\.[a-z0-9]+$/, '') === lower || fp.replace(/\.[a-z0-9]+$/, '').slice(-(lower.length + 1)) === '/' + lower) {
        hit = state.files[i].path;
        break;
      }
    }
    if (hit) {
      openProjectFile(hit);
    } else {
      post({ cmd: 'codeIntelInspectStock', stockPath: p });
    }
  }

  /* -------------------------------------------------------------------------
   * Flush Bottom Dock: Problems | Build Output | Lua Debugger
   * ------------------------------------------------------------------------- */
  function setProblemsExpanded(expanded) {
    state.problemsExpanded = !!expanded;
    var drawer = byId('problemsDrawer');
    var btn = byId('btnToggleProblems');
    var caret = byId('problemsCaretSvg');
    if (drawer) drawer.classList.toggle('collapsed', !state.problemsExpanded);
    if (btn) btn.setAttribute('aria-expanded', state.problemsExpanded ? 'true' : 'false');
    if (caret) {
      caret.innerHTML = '<use href="' + (state.problemsExpanded ? '#icon-chevron-down' : '#icon-chevron-up') + '"></use>';
    }
    var sp = byId('splitBottom');
    if (sp) sp.hidden = !state.problemsExpanded;
    var mi = byId('menuViewProblems');
    if (mi) mi.setAttribute('aria-checked', state.problemsExpanded ? 'true' : 'false');
    syncDockActions();
    if (state.problemsExpanded && state.dockTab === 'output') {
      var log = byId('buildOutputLog');
      if (log) log.scrollTop = log.scrollHeight;
    }
  }

  function syncDockActions() {
    var hasDiags = !!(state.lastVerify && Array.isArray(state.lastVerify.diagnostics) && state.lastVerify.diagnostics.length > 0);
    var filt = byId('problemFilterSelect');
    var fixAllBtn = byId('btnFixAll');
    var clearBtn = byId('btnClearOutput');
    if (filt) filt.hidden = !(state.problemsExpanded && state.dockTab === 'problems' && hasDiags);
    if (fixAllBtn) {
      fixAllBtn.hidden = !(state.dockTab === 'problems' && state.lastFixCount > 0);
      fixAllBtn.disabled = (state.lastFixCount === 0);
    }
    if (clearBtn) clearBtn.hidden = !(state.problemsExpanded && state.dockTab === 'output');
  }

  function setDockTab(tab, forceExpand) {
    var next = (tab === 'output' || tab === 'search') ? tab : 'problems';
    if (forceExpand === undefined && state.dockTab === next && state.problemsExpanded) {
      setProblemsExpanded(false);
      return;
    }
    state.dockTab = next;
    var map = [
      ['dockTabProblems', 'problemsList', 'problems'],
      ['dockTabOutput', 'buildOutputLog', 'output'],
      ['dockTabSearch', 'problemsSearchPane', 'search']
    ];
    for (var i = 0; i < map.length; i++) {
      var on = (map[i][2] === next);
      var t = byId(map[i][0]);
      var pane = byId(map[i][1]);
      if (t) { t.classList.toggle('active', on); t.setAttribute('aria-selected', on ? 'true' : 'false'); }
      if (pane) pane.hidden = !on;
    }
    if (forceExpand !== false) setProblemsExpanded(true);
    else syncDockActions();
  }

  /* -------------------------------------------------------------------------
   * Mod-Wide Search & Replace (Ctrl+Shift+F) & Find All References (Shift+F12)
   * ------------------------------------------------------------------------- */
  function highlightMatchPreviewHtml(previewStr, col1, endCol1, fallbackQuery) {
    var raw = String(previewStr == null ? '' : previewStr);
    if (typeof col1 === 'number' && typeof endCol1 === 'number' && col1 >= 1 && endCol1 > col1) {
      var s = Math.max(0, Math.min(raw.length, col1 - 1));
      var e = Math.max(s, Math.min(raw.length, endCol1 - 1));
      if (e > s) {
        return escapeHtml(raw.slice(0, s)) +
               '<span class="df-search-hit-mark">' + escapeHtml(raw.slice(s, e)) + '</span>' +
               escapeHtml(raw.slice(e));
      }
    }
    if (fallbackQuery && !state.modSearch.regex) {
      var idx = state.modSearch.caseSens
        ? raw.indexOf(fallbackQuery)
        : raw.toLowerCase().indexOf(fallbackQuery.toLowerCase());
      if (idx >= 0) {
        return escapeHtml(raw.slice(0, idx)) +
               '<span class="df-search-hit-mark">' + escapeHtml(raw.slice(idx, idx + fallbackQuery.length)) + '</span>' +
               escapeHtml(raw.slice(idx + fallbackQuery.length));
      }
    }
    return escapeHtml(raw);
  }

  function renderGroupedModHits(headerText, entries, fallbackQuery) {
    var host = byId('modSearchResults');
    var sumEl = byId('searchSummaryText');
    if (sumEl) {
      sumEl.textContent = entries.length > 0 ? (entries.length + (entries.length === 1 ? ' match' : ' matches')) : '';
    }
    if (!host) return;
    if (!entries.length) {
      host.innerHTML = '<div class="df-search-head-note"><span>' + escapeHtml(headerText) + '</span></div>' +
                       '<div class="list-empty">No matching occurrences found in the active mod.</div>';
      return;
    }
    var byFile = Object.create(null);
    var fileOrder = [];
    for (var i = 0; i < entries.length; i++) {
      var item = entries[i];
      var rp = normalizeTreePath(item.relPath || '');
      if (!rp) continue;
      if (!byFile[rp]) {
        byFile[rp] = [];
        fileOrder.push(rp);
      }
      byFile[rp].push(item);
    }

    var html = '<div class="df-search-head-note"><span>' + escapeHtml(headerText) + '</span><span>' +
               fileOrder.length + (fileOrder.length === 1 ? ' file' : ' files') + '</span></div>';
    for (var fi = 0; fi < fileOrder.length; fi++) {
      var fPath = fileOrder[fi];
      var hits = byFile[fPath];
      var vis = ws.fileVisual(fPath, '');
      html += '<div class="df-search-file-group">' +
        '<div class="df-search-file-head">' +
          ws.toneIcon(vis.icon, vis.tone) +
          '<span>' + escapeHtml(fPath) + '</span>' +
          '<span class="df-count">' + hits.length + '</span>' +
        '</div>';
      for (var hi = 0; hi < hits.length; hi++) {
        var h = hits[hi];
        var ln = h.line || 1;
        var cl = h.col || 1;
        html += '<button type="button" class="df-search-hit-row" data-search-file="' + escapeHtml(fPath) +
                '" data-search-line="' + ln + '" data-search-col="' + cl + '">' +
          '<span class="df-search-hit-loc">' + ln + ':' + cl + '</span>' +
          (h.role ? '<span class="df-search-hit-role">' + escapeHtml(h.role) + '</span>' : '') +
          '<span class="df-search-hit-preview">' + highlightMatchPreviewHtml(h.preview || '', h.col, h.endCol, fallbackQuery) + '</span>' +
        '</button>';
      }
      html += '</div>';
    }
    host.innerHTML = html;
  }

  function openModSearchDock(prefillOpt) {
    closeMenus();
    setDockTab('search', true);
    var inp = byId('modSearchInput');
    if (!inp) return;
    if (typeof prefillOpt === 'string' && prefillOpt) {
      inp.value = prefillOpt;
    } else if (!inp.value) {
      var ta = byId('codeTextarea');
      if (ta && ta.selectionEnd > ta.selectionStart) {
        var sel = ta.value.slice(ta.selectionStart, ta.selectionEnd);
        if (sel.indexOf('\n') === -1 && sel.length <= 120) inp.value = sel;
      } else if (codeIntel && codeIntel.getSymbolAtCursor) {
        var sym = codeIntel.getSymbolAtCursor();
        if (sym && sym.name && sym.name.length <= 80) inp.value = sym.name;
      }
    }
    setTimeout(function () { inp.focus(); inp.select(); }, 0);
  }

  function runModWideSearch(applyReplace) {
    var inp = byId('modSearchInput');
    var repInp = byId('modReplaceInput');
    var globInp = byId('modSearchGlob');
    var q = inp ? inp.value : '';
    if (!q) {
      toast('Enter a search query first.', 'info');
      if (inp) inp.focus();
      return;
    }
    setDockTab('search', true);
    var reqId = ++state.reqSeq;
    state.modSearch.activeReqId = reqId;
    var host = byId('modSearchResults');
    if (host) {
      host.innerHTML = '<div class="list-empty">' + (applyReplace ? 'Replacing across mod files...' : 'Searching mod files...') + '</div>';
    }
    post({
      cmd: 'codeIntelSearchMod',
      reqId: reqId,
      query: q,
      replace: repInp ? repInp.value : '',
      caseSensitive: !!state.modSearch.caseSens,
      wholeWord: !!state.modSearch.wholeWord,
      regex: !!state.modSearch.regex,
      fileGlob: globInp ? (globInp.value || '').trim() : '',
      applyReplace: !!applyReplace
    });
  }

  function triggerModReferencesSearch(req) {
    if (!req || !req.relPath) return;
    closeMenus();
    setDockTab('search', true);
    var reqId = ++state.reqSeq;
    state.modSearch.activeRefReqId = reqId;
    var host = byId('modSearchResults');
    if (host) {
      host.innerHTML = '<div class="list-empty">Finding all references' + (req.symbol ? (' to `' + escapeHtml(req.symbol) + '`') : '') + '...</div>';
    }
    post({
      cmd: 'codeIntelReferences',
      reqId: reqId,
      relPath: req.relPath,
      text: req.text || '',
      line: req.line || 1,
      col: req.col || 1
    });
  }

  /* -------------------------------------------------------------------------
   * Side-by-Side Split Code Editor (#secondaryCodePane / Ctrl+\)
   * ------------------------------------------------------------------------- */
  function isFormat2DeclFile(relPath, content) {
    var norm = normalizeTreePath(relPath || '');
    if (!/\.decl$/i.test(norm)) return false;
    if (/^decls\//i.test(norm)) return false;
    return !!extractDeclFirstType(content || '') || /^(entities|weapons|materials|effects|sounds|environments|player)\//i.test(norm);
  }

  function renderSecondaryCodeBuffer(text, relOrLang, categoryHint, editable, metaText) {
    var ta2 = byId('secondaryCodeTextarea');
    var pre2 = byId('secondaryCodeHighlight');
    var gut2 = byId('secondaryCodeGutter');
    var saveBtn2 = byId('btnSaveSecondaryFile');
    var dirtyDot2 = byId('secondaryDirtyDot');
    var metaEl2 = byId('secondaryCodeMeta');
    if (!ta2 || !pre2 || !gut2) return;

    var clean = String(text == null ? '' : text).replace(/\r\n/g, '\n').replace(/\r/g, '\n');
    if (ta2.value !== clean) ta2.value = clean;
    ta2.readOnly = !editable;

    var hlInfo = (window.DoomforgeCodeIntel && window.DoomforgeCodeIntel.highlightTextBlockHtml)
      ? window.DoomforgeCodeIntel.highlightTextBlockHtml(clean, relOrLang, categoryHint)
      : { lineCount: clean.split('\n').length, html: escapeHtml(clean) };
    pre2.innerHTML = '<div class="df-sec-hl-inner">' + hlInfo.html + '\n</div>';

    var nums = new Array(hlInfo.lineCount);
    for (var i = 0; i < hlInfo.lineCount; i++) nums[i] = String(i + 1);
    gut2.textContent = nums.join('\n');
    syncSecondaryCodeScroll();

    if (saveBtn2) {
      saveBtn2.hidden = !editable;
      saveBtn2.disabled = !editable || !state.secondaryCode.dirty;
    }
    if (dirtyDot2) dirtyDot2.hidden = !(editable && state.secondaryCode.dirty);
    if (metaEl2) metaEl2.textContent = metaText || '';
  }

  function syncSecondaryCodeScroll() {
    var ta2 = byId('secondaryCodeTextarea');
    var pre2 = byId('secondaryCodeHighlight');
    var gut2 = byId('secondaryCodeGutter');
    if (!ta2 || !pre2 || !gut2) return;
    var inner = pre2.querySelector('.df-sec-hl-inner');
    var st = ta2.scrollTop || 0;
    var sl = ta2.scrollLeft || 0;
    if (inner) inner.style.transform = 'translate(' + (-sl) + 'px, ' + (-st) + 'px)';
    gut2.style.transform = 'translateY(' + (-st) + 'px)';
  }

  function requestSecondaryCompiledPreviewNow() {
    if (!state.secondaryCode.open || state.secondaryCode.target !== '__compiled__') return;
    if (!state.openRelPath || !/\.decl$/i.test(state.openRelPath)) {
      renderSecondaryCodeBuffer('// Open a Format-2 .decl file on the left to inspect its lowered DOOM 2016 engine declaration.\n', 'preview.decl', 'decl', false, 'Read-only preview');
      return;
    }
    var txt = codeIntel ? codeIntel.getCanonicalText() : (byId('codeTextarea') ? byId('codeTextarea').value : state.savedContent);
    post({ cmd: 'codeIntelCompilePreview', relPath: state.openRelPath, text: txt, targetPane: 'split' });
  }

  function scheduleSecondaryCompiledRefresh() {
    if (!state.secondaryCode.open || state.secondaryCode.target !== '__compiled__') return;
    if (state.secondaryCode.compileTimer) clearTimeout(state.secondaryCode.compileTimer);
    state.secondaryCode.compileTimer = setTimeout(requestSecondaryCompiledPreviewNow, 120);
  }

  function populateSecondaryCodeSelect(autoPick) {
    var sel = byId('secondaryCodeTargetSelect');
    if (!sel) return;
    var act = getActiveTab();
    var primRel = normalizeTreePath(state.openRelPath || '');
    var primLow = primRel.toLowerCase();
    var primText = codeIntel ? codeIntel.getCanonicalText() : (byId('codeTextarea') ? byId('codeTextarea').value : state.savedContent);
    var isDecl = /\.decl$/i.test(primRel);
    var isFmt2 = isFormat2DeclFile(primRel, primText);

    var html = '';
    var validValues = Object.create(null);

    if (isDecl) {
      html += '<option value="__compiled__">Live Compiled Engine Decl</option>';
      validValues.__compiled__ = true;
    }

    var firstSliceSibling = '';
    if (act && act.kind === 'unit' && Array.isArray(act.members) && act.members.length > 0) {
      var sliceOpts = '';
      for (var mi = 0; mi < act.members.length; mi++) {
        var m = act.members[mi];
        var mp = normalizeTreePath(m.path || '');
        if (!mp) continue;
        var mLow = mp.toLowerCase();
        if (mLow === primLow) continue;
        if (!firstSliceSibling && m.editable) firstSliceSibling = mp;
        validValues[mp] = true;
        sliceOpts += '<option value="' + escapeHtml(mp) + '">' + escapeHtml(mp + ' (' + humanMemberRole(m.role) + ')') + '</option>';
      }
      if (sliceOpts) {
        html += '<optgroup label="Active Unit Slice">' + sliceOpts + '</optgroup>';
      }
    }

    var firstOtherModFile = '';
    var modOpts = '';
    for (var fi = 0; fi < state.files.length; fi++) {
      var fp = normalizeTreePath(state.files[fi].path || '');
      if (!fp || validValues[fp] || fp.toLowerCase() === primLow) continue;
      if (!firstOtherModFile) firstOtherModFile = fp;
      validValues[fp] = true;
      modOpts += '<option value="' + escapeHtml(fp) + '">' + escapeHtml(fp) + '</option>';
    }
    if (modOpts) {
      html += '<optgroup label="Mod Files">' + modOpts + '</optgroup>';
    }
    if (!html && primRel) {
      html = '<option value="' + escapeHtml(primRel) + '">' + escapeHtml(primRel) + '</option>';
      validValues[primRel] = true;
    }
    sel.innerHTML = html;

    var nextTarget = state.secondaryCode.target;
    if (autoPick || !nextTarget || !validValues[nextTarget]) {
      if (isFmt2 && validValues.__compiled__) nextTarget = '__compiled__';
      else if (firstSliceSibling) nextTarget = firstSliceSibling;
      else if (validValues.__compiled__) nextTarget = '__compiled__';
      else if (firstOtherModFile) nextTarget = firstOtherModFile;
      else nextTarget = sel.options.length > 0 ? sel.options[0].value : '';
    }
    if (nextTarget) sel.value = nextTarget;
    state.secondaryCode.target = sel.value || nextTarget;
  }

  function loadSecondaryCodeTarget(targetVal) {
    state.secondaryCode.target = targetVal || '';
    state.secondaryCode.dirty = false;
    if (!state.secondaryCode.open) return;

    if (targetVal === '__compiled__') {
      state.secondaryCode.relPath = '';
      state.secondaryCode.editable = false;
      state.secondaryCode.binaryFormat = '';
      state.secondaryCode.savedContent = '';
      state.secondaryCode.content = '';
      renderSecondaryCodeBuffer('// Compiling Format-2 declaration...\n', 'compiled.decl', 'decl', false, 'Live lowered DOOM 2016 decl');
      requestSecondaryCompiledPreviewNow();
      return;
    }
    if (!targetVal) {
      renderSecondaryCodeBuffer('// Select a file or declaration to view side by side.\n', 'empty.txt', 'text', false, '');
      return;
    }
    var norm = normalizeTreePath(targetVal);
    state.secondaryCode.relPath = norm;
    var act = getActiveTab();
    var cached = (act && act.kind === 'unit' && act.memberBuffers) ? act.memberBuffers[norm.toLowerCase()] : null;
    if (cached) {
      state.secondaryCode.category = cached.category || 'text';
      state.secondaryCode.editable = !!cached.editable;
      state.secondaryCode.savedContent = cached.savedContent || '';
      state.secondaryCode.content = cached.content != null ? cached.content : state.secondaryCode.savedContent;
      state.secondaryCode.dirty = !!cached.dirty;
      renderSecondaryCodeBuffer(state.secondaryCode.content, norm, state.secondaryCode.category, state.secondaryCode.editable, '');
    }
    post({ cmd: 'readSecondaryFile', relPath: norm });
  }

  function saveSecondaryCodeFile() {
    if (!state.secondaryCode.open || !state.secondaryCode.editable || !state.secondaryCode.relPath) return;
    var ta2 = byId('secondaryCodeTextarea');
    if (!ta2) return;
    state.secondaryCode.content = ta2.value;
    post({ cmd: 'saveSecondaryFile', relPath: state.secondaryCode.relPath, content: ta2.value });
  }

  function setSecondaryCodeOpen(open) {
    var wantOpen = !!open;
    if (wantOpen) {
      var act = getActiveTab();
      if (act && act.kind !== 'sandbox') {
        if (act.viewMode !== 'code') setTabViewMode('code');
        if (state.activeSubTab !== 'code') switchSubTab('code');
      }
    }
    state.secondaryCode.open = wantOpen;
    var pane = byId('secondaryCodePane');
    var sp = byId('splitCodeInner');
    var paneCode = byId('paneCode');
    if (pane) pane.hidden = !wantOpen;
    if (sp) sp.hidden = !wantOpen;
    if (paneCode) paneCode.style.setProperty('--df-sec-code-w', Math.round(state.secondaryCode.widthPct) + '%');
    syncEditorHeader();
    if (wantOpen) {
      populateSecondaryCodeSelect(true);
      loadSecondaryCodeTarget(state.secondaryCode.target);
    } else if (state.secondaryCode.compileTimer) {
      clearTimeout(state.secondaryCode.compileTimer);
      state.secondaryCode.compileTimer = null;
    }
    if (codeIntel) codeIntel.refresh();
  }

  function toggleSecondaryCodePane() {
    setSecondaryCodeOpen(!state.secondaryCode.open);
  }

  function pad2(n) { return (n < 10 ? '0' : '') + n; }

  function logOutput(text, tone) {
    var host = byId('buildOutputLog');
    if (!host || !text) return;
    var d = new Date();
    var line = document.createElement('div');
    line.className = 'df-log-line' + (tone ? ' ' + tone : '');
    line.innerHTML = '<span class="df-log-time">' + pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds()) +
      '</span><span class="df-log-msg">' + escapeHtml(text) + '</span>';
    host.appendChild(line);
    while (host.childNodes.length > 500) host.removeChild(host.firstChild);
    host.scrollTop = host.scrollHeight;
  }

  function runOfflineSim(ticksOpt) {
    var ticks = parseInt(ticksOpt, 10) || state.simTicksChoice || 300;
    state.simTicksChoice = ticks;
    state.simRunning = true;
    openSandboxTab(false);
    renderSandboxStage();
    post({ cmd: 'runOfflineSim', ticks: ticks });
  }

  function renderVerifyResult(res) {
    state.lastVerify = res;
    state.undoCount = typeof res.undoCount === 'number' ? res.undoCount : state.undoCount;
    modals.setLastVerify(res);

    var diags = res.diagnostics || [];
    if (codeIntel) codeIntel.setVerifyDiagnostics(diags);
    var ms = (typeof res.warmMs === 'number' && res.warmMs > 0) ? res.warmMs : res.coldMs;
    logOutput('Verify: ' + (res.layersExecuted || 0) + ' layers, ' + (res.errorCount || 0) + ' errors, ' +
      (res.warningCount || 0) + ' warnings' + (typeof ms === 'number' ? ' in ' + ms.toFixed(1) + ' ms' : ''),
      (res.errorCount || 0) > 0 ? 'err' : ((res.warningCount || 0) > 0 ? 'warn' : 'ok'));
    if (diags.length > 0 && state.autoExpandProblems) {
      setDockTab('problems', true);
    } else if (diags.length === 0) {
      setProblemsExpanded(false);
    }
    renderProblemsList();
  }

  function isPlayCrashProblem(d) {
    if (!d) return false;
    var c = String(d.code || '');
    if (c === 'CI_DECL_LIST_SPARSE_HOLE' || c === 'CI_DECL_NULL_RENDERPARM') return true;
    return /^Play crash:/i.test(String(d.message || ''));
  }

  function renderProblemsList() {
    var host = byId('problemsList');
    var sumEl = byId('problemsSummaryText');
    var tabEl = byId('dockTabProblems');
    var res = state.lastVerify;
    var liveRaw = (codeIntel && typeof codeIntel.getMergedDiagnostics === 'function' && state.openRelPath)
      ? codeIntel.getMergedDiagnostics()
      : [];

    if (!res && (!liveRaw || !liveRaw.length)) {
      if (sumEl) {
        sumEl.textContent = '';
        sumEl.className = 'df-problems-summary';
      }
      if (tabEl) {
        tabEl.classList.remove('has-errors', 'has-warnings');
      }
      state.lastFixCount = 0;
      syncDockActions();
      return;
    }

    var verifyDiags = res ? (res.diagnostics || []) : [];
    var diags = verifyDiags.slice();
    var seenVerify = Object.create(null);
    var verifyFixCnt = 0;
    for (var k = 0; k < verifyDiags.length; k++) {
      var vd = verifyDiags[k];
      var vFile = String(vd.file || '').replace(/\\/g, '/').toLowerCase();
      seenVerify[vFile + '|' + (vd.line || 1) + '|' + (vd.code || '')] = true;
      if (vd.hasFix) verifyFixCnt++;
    }
    if (liveRaw && liveRaw.length && state.openRelPath) {
      var openLow = String(state.openRelPath).replace(/\\/g, '/').toLowerCase();
      for (var li = 0; li < liveRaw.length; li++) {
        var ld = liveRaw[li];
        if (!ld || ld.verifyDiagIndex >= 0) continue;
        var lKey = openLow + '|' + (ld.line || 1) + '|' + (ld.code || '');
        if (seenVerify[lKey]) continue;
        seenVerify[lKey] = true;
        diags.push({
          severity: ld.severity || 'warning',
          code: ld.code || '',
          layer: ld.layer || 2,
          file: state.openRelPath,
          line: ld.line || 1,
          message: ld.message || '',
          hasFix: !!ld.hasFix,
          fix: ld.fix || null,
          _liveCiDiag: ld
        });
      }
    }

    var errCnt = 0, warnCnt = 0;
    for (var i = 0; i < diags.length; i++) {
      if (diags[i].severity === 'error') errCnt++;
      else if (diags[i].severity === 'warning') warnCnt++;
    }
    state.lastFixCount = verifyFixCnt;

    if (sumEl) {
      if (diags.length === 0) {
        sumEl.textContent = 'No issues';
        sumEl.className = 'df-problems-summary';
      } else {
        var parts = [];
        if (errCnt > 0) parts.push(errCnt + (errCnt === 1 ? ' error' : ' errors'));
        if (warnCnt > 0) parts.push(warnCnt + (warnCnt === 1 ? ' warning' : ' warnings'));
        if (!parts.length) parts.push(diags.length + ' notes');
        sumEl.textContent = parts.join(', ');
        sumEl.className = 'df-problems-summary ' + (errCnt > 0 ? 'has-errors' : 'has-warnings');
      }
    }
    if (tabEl) {
      tabEl.classList.toggle('has-errors', errCnt > 0);
      tabEl.classList.toggle('has-warnings', errCnt === 0 && warnCnt > 0);
    }
    syncDockActions();

    if (!host) return;

    var visible = diags.filter(function (d) {
      if (state.problemFilter === 'error') return d.severity === 'error';
      if (state.problemFilter === 'warning') return d.severity === 'warning';
      if (state.problemFilter === 'fixable') return !!d.hasFix;
      return true;
    });
    state._visibleProblems = visible;

    if (!visible.length) {
      host.innerHTML = '<div class="list-empty">' +
        (diags.length === 0
          ? 'No issues found across declarations, cooked assets, budgets, and co-op simulation.'
          : 'No diagnostics match the selected filter.') +
        '</div>';
      return;
    }

    host.innerHTML = '';
    for (var vi = 0; vi < visible.length; vi++) {
      var d = visible[vi];
      var isCrash = isPlayCrashProblem(d);
      var row = document.createElement('div');
      row.className = 'df-prob-row' + (isCrash ? ' is-play-crash' : '');
      row.setAttribute('data-diag-code', d.code || '');
      row.title = 'Layer ' + d.layer + (d.code ? (' - ' + d.code) : '');

      var sevCls = d.severity === 'error' ? 'err' : (d.severity === 'warning' ? 'warn' : 'info');
      var sevIcon = d.severity === 'error' ? '#icon-triangle-alert' : '#icon-circle-info';
      var locText = (d.file ? d.file : 'mod.json') + (d.line > 0 ? ':' + d.line : '');
      var displayMsg = isCrash ? String(d.message || '').replace(/^Play crash:\s*/i, '') : String(d.message || '');

      var html =
        '<span class="df-prob-sev ' + sevCls + '"><svg class="ui-icon"><use href="' + sevIcon + '"></use></svg></span>' +
        (isCrash ? '<span class="df-prob-crash">Play crash</span>' : '') +
        '<span class="df-prob-msg" title="' + escapeHtml(d.message) + '">' + escapeHtml(displayMsg) + '</span>' +
        '<span class="df-prob-layer">Layer ' + escapeHtml(d.layer) + '</span>' +
        '<button type="button" class="st-link df-prob-loc" data-open-file="' + escapeHtml(d.file || '') + '" data-open-line="' + (d.line || 1) + '">' + escapeHtml(locText) + '</button>';

      if (d.hasFix) {
        if (d._liveCiDiag) {
          html += '<button type="button" class="btn st-btn small btn-ci-quick-fix" data-ci-fix-idx="' + vi + '" title="' +
                  escapeHtml((d.fix && d.fix.summary) || 'Apply automatic fix') + '">Fix</button>';
        } else {
          html += '<button type="button" class="btn st-btn small btn-quick-fix" data-fix-idx="' + d.index + '" title="' +
                  escapeHtml((d.fix && d.fix.summary) || 'Apply automatic fix') + '">Fix</button>';
        }
      }

      row.innerHTML = html;
      host.appendChild(row);
    }
  }

  /* -------------------------------------------------------------------------
   * AI Proposal Review Banner
   * ------------------------------------------------------------------------- */
  function renderProposals(list) {
    state.proposals = Array.isArray(list) ? list : [];
    var banner = byId('proposalBanner');
    var idleNote = byId('proposalIdleNote');
    if (idleNote) {
      idleNote.hidden = (state.proposals.length === 0);
      idleNote.textContent = state.proposals.length + (state.proposals.length === 1 ? ' proposal' : ' proposals');
    }
    if (!banner) return;

    if (!state.proposals.length) {
      banner.hidden = true;
      if (byId('proposalDiffPane')) byId('proposalDiffPane').hidden = true;
      viewport.setSplitPreview(false);
      return;
    }

    var top = state.proposals[0];
    banner.hidden = false;
    if (byId('proposalCountPill')) byId('proposalCountPill').textContent = state.proposals.length + ' pending';
    if (byId('proposalMetaText')) {
      byId('proposalMetaText').textContent = (top.relPath || '') + (top.rationale ? (' -- ' + top.rationale) : '');
    }
    if (byId('proposalBeforePre')) byId('proposalBeforePre').textContent = top.beforeText || '(new file)';
    if (byId('proposalAfterPre')) byId('proposalAfterPre').textContent = top.afterText || top.diff || '';
  }

  /* -------------------------------------------------------------------------
   * Multi-Tab Document Manager, Per-Tab Visual | Split | Code, Mod Overview,
   * Play Sandbox Tab, Stock / Compiled Tabs, & Adaptive Workspace Layout
   * ------------------------------------------------------------------------- */
  function findExactTab(tabId) {
    for (var i = 0; i < state.openTabs.length; i++) {
      if (state.openTabs[i].id === tabId) return state.openTabs[i];
    }
    return null;
  }

  function findTab(tabId) {
    var exact = findExactTab(tabId);
    if (exact) return exact;
    if (typeof tabId === 'string' && tabId.indexOf('file:') === 0) {
      var wantRel = tabId.slice(5).toLowerCase();
      for (var i = 0; i < state.openTabs.length; i++) {
        var t = state.openTabs[i];
        if (t.kind !== 'unit') continue;
        if ((t.relPath && t.relPath.toLowerCase() === wantRel) ||
            (t.primaryFile && t.primaryFile.toLowerCase() === wantRel)) {
          return t;
        }
      }
    }
    return null;
  }

  function anyUnitMemberDirty(tab) {
    if (!tab || tab.kind !== 'unit' || !tab.memberBuffers) return false;
    for (var k in tab.memberBuffers) {
      if (tab.memberBuffers[k] && tab.memberBuffers[k].dirty) return true;
    }
    return false;
  }

  function getActiveTab() {
    return findTab(state.activeTabId);
  }

  function extractDeclFirstType(text) {
    var m = /(?:^|\n|\{)\s*type\s+"?([a-zA-Z0-9_]+)"?/i.exec(String(text || '').slice(0, 1200));
    return m ? m[1].toLowerCase() : '';
  }

  function inferTabDomain(relPath, content, category) {
    var p = normalizeTreePath(relPath).toLowerCase();
    if (p === 'mod.json') {
      return { domain: 'manifest', matFxMode: 'material', supportsVisual: true, supportsSplit: false };
    }
    if (/(\.world\.json|\.map)$/.test(p) || p.indexOf('map-modules/') === 0 || p.indexOf('.studio/sources/rooms/') === 0) {
      return { domain: 'world', matFxMode: 'material', supportsVisual: true, supportsSplit: true };
    }
    if (/(\.fx\.json|\.fga)$/.test(p) || p.indexOf('effects/') === 0 || p.indexOf('particles/') === 0 ||
        p.indexOf('decls/fx/') === 0 || p.indexOf('decls/particle/') === 0) {
      return { domain: 'material', matFxMode: 'fx', supportsVisual: true, supportsSplit: true };
    }
    if (p.indexOf('materials/') === 0 || p.indexOf('virtual-textures/') === 0 ||
        p.indexOf('images/') === 0 || p.indexOf('textures/') === 0 || p.indexOf('decls/material') === 0) {
      return { domain: 'material', matFxMode: 'material', supportsVisual: true, supportsSplit: true };
    }
    if (/(\.wav|\.ogg|\.flac|\.bnk)$/.test(p) || p.indexOf('sounds/') === 0 || p.indexOf('audio/') === 0 ||
        p.indexOf('decls/sound') === 0) {
      return { domain: 'audio', matFxMode: 'material', supportsVisual: true, supportsSplit: true };
    }
    if (/(\.swf|\.bswf|\.hud\.json|\.native_hud\.json|\.ui\.json|\.ttf|\.otf)$/.test(p) ||
        p.indexOf('movies/') === 0 || p.indexOf('player/huds/') === 0 || p.indexOf('fonts/') === 0) {
      return { domain: 'hud', matFxMode: 'material', supportsVisual: true, supportsSplit: true };
    }
    if (/(\.weapon\.json)$/.test(p) || p.indexOf('weapons/') === 0 || p.indexOf('decls/weapon/') === 0) {
      return { domain: 'weapons', matFxMode: 'material', supportsVisual: true, supportsSplit: true };
    }
    if (/(\.bmodel|\.bmd6model|\.bmd6skl|\.bmd6anim|\.glb|\.gltf|\.fbx|\.obj|\.enemy\.json)$/.test(p) ||
        p.indexOf('meshes/') === 0 || p.indexOf('animations/') === 0 || p.indexOf('collision/') === 0 ||
        p.indexOf('.studio/sources/models/') === 0) {
      return { domain: 'md6', matFxMode: 'material', supportsVisual: true, supportsSplit: true };
    }
    if (/(\.lua|\.graph\.json|\.state\.json)$/.test(p) || category === 'lua') {
      return { domain: 'lua', matFxMode: 'material', supportsVisual: true, supportsSplit: false };
    }
    if (/\.decl$/.test(p) || category === 'decl') {
      var dtype = extractDeclFirstType(content);
      if (dtype === 'weapon' || dtype === 'player_skin' || dtype === 'equipment' ||
          dtype === 'powerup' || dtype === 'status_effect' || dtype === 'perk' || dtype === 'loot_pool') {
        return { domain: 'weapons', matFxMode: 'material', supportsVisual: true, supportsSplit: true };
      }
      if (dtype === 'hud' || dtype === 'gui_terminal' || dtype === 'crosshair') {
        return { domain: 'hud', matFxMode: 'material', supportsVisual: true, supportsSplit: true };
      }
      if (dtype === 'effect' || dtype === 'fx_emitter' || dtype === 'particle') {
        return { domain: 'material', matFxMode: 'fx', supportsVisual: true, supportsSplit: true };
      }
      if (dtype === 'layered' || dtype === 'recolourable' || dtype === 'sky' || dtype === 'ribbon' ||
          dtype === 'distortion' || dtype === 'softsurface' || dtype === 'environment' ||
          dtype === 'atmosphere_theme' || p.indexOf('environments/') === 0) {
        return { domain: 'material', matFxMode: 'material', supportsVisual: true, supportsSplit: true };
      }
      if (dtype === 'sound' || dtype === 'speech' || dtype === 'music_pack' ||
          dtype === 'dialogue' || dtype === 'subtitle_pack' || dtype === 'codex_entry') {
        return { domain: 'audio', matFxMode: 'material', supportsVisual: true, supportsSplit: true };
      }
      if (dtype === 'module') {
        return { domain: 'world', matFxMode: 'material', supportsVisual: true, supportsSplit: true };
      }
      if (dtype === 'logic_node' || dtype === 'vehicle' || dtype === 'turret' ||
          dtype === 'squadmate' || dtype === 'wave_director' || dtype === 'prefab_kit' || dtype === 'episode') {
        return { domain: 'gameplay', matFxMode: 'material', supportsVisual: true, supportsSplit: true };
      }
      if (p.indexOf('entities/') === 0 || dtype === 'enemy' || dtype === 'playable_demon' ||
          dtype === 'prop' || dtype === 'entity' || dtype === 'wound') {
        return { domain: 'md6', matFxMode: 'material', supportsVisual: true, supportsSplit: true };
      }
    }
    return { domain: 'scene', matFxMode: 'material', supportsVisual: false, supportsSplit: false };
  }

  function defaultViewModeForTab(tab) {
    if (tab.kind === 'sandbox') return 'visual';
    if (tab.kind === 'stock' || tab.kind === 'compiled') return 'code';
    if (state.defaultEditorMode === 'code') return 'code';
    if (tab.domain === 'manifest') return 'visual';
    if (tab.domain === 'lua' || tab.domain === 'scene' || !tab.supportsVisual) return 'code';
    if (tab.relPath && /\.(bmodel|bmd6model|obj|glb|gltf|fbx|map|world\.json|hud\.json|enemy\.json|weapon\.json|fx\.json)$/i.test(tab.relPath)) {
      return 'visual';
    }
    return tab.supportsSplit ? 'split' : 'code';
  }

  function saveActiveTabBufferState() {
    var cur = getActiveTab();
    if (!cur || cur.kind === 'sandbox') return;
    var ta = byId('codeTextarea');
    if (codeIntel && cur.relPath === state.openRelPath) {
      cur.content = codeIntel.getCanonicalText();
    } else if (ta && cur.relPath === state.openRelPath) {
      cur.content = ta.value;
    }
    var curMemberDirty = !!(cur.editable && cur.content !== cur.savedContent);
    cur.cstFields = Array.isArray(state.cstFields) ? state.cstFields.slice() : [];
    cur.subTab = state.activeSubTab;
    if (ta) {
      cur.selStart = ta.selectionStart || 0;
      cur.selEnd = ta.selectionEnd || 0;
      cur.scrollTop = ta.scrollTop || 0;
    }
    if (cur.kind === 'unit' && cur.relPath) {
      if (!cur.memberBuffers) cur.memberBuffers = Object.create(null);
      var mLow = normalizeTreePath(cur.relPath).toLowerCase();
      cur.memberBuffers[mLow] = {
        relPath: cur.relPath,
        category: cur.category || 'text',
        editable: !!cur.editable,
        binaryFormat: cur.binaryFormat || '',
        hexPreview: cur.hexPreview || '',
        fileSize: cur.fileSize || 0,
        savedContent: cur.savedContent || '',
        content: cur.content != null ? cur.content : '',
        dirty: curMemberDirty,
        cstFields: cur.cstFields.slice(),
        selStart: cur.selStart || 0,
        selEnd: cur.selEnd || 0,
        scrollTop: cur.scrollTop || 0
      };
      cur.dirty = curMemberDirty || anyUnitMemberDirty(cur);
    } else {
      cur.dirty = curMemberDirty;
    }
  }

  function renderEmptyWorkspaceState() {
    var host = byId('emptyWorkspaceContent');
    if (!host) return;
    if (!state.modDir) {
      host.innerHTML =
        '<div class="df-empty-ws-head">' +
          ws.toneIcon('package', 'gold') +
          '<h2 class="df-empty-ws-title">Open or create a DOOM 2016 mod</h2>' +
        '</div>' +
        '<p class="df-empty-ws-sub">Doomforge works on one standalone Format-2 mod folder at a time. Open a mod from your local Snapmap+ mods folder or scaffold a clean starter workspace.</p>' +
        '<div class="df-empty-ws-actions">' +
          '<button type="button" class="btn st-btn primary" id="btnEmptyOpenMod">Open Mod...</button>' +
          '<button type="button" class="btn st-btn" id="btnEmptyNewMod">New Mod...</button>' +
        '</div>' +
        '<div class="df-empty-ws-shortcuts">' +
          '<div class="df-empty-ws-sc-row"><span>Command Palette &amp; Quick-Open</span><kbd class="df-kbd">Ctrl+K</kbd></div>' +
          '<div class="df-empty-ws-sc-row"><span>Toggle Explorer</span><kbd class="df-kbd">Ctrl+B</kbd></div>' +
        '</div>';
      if (byId('btnEmptyOpenMod')) byId('btnEmptyOpenMod').addEventListener('click', function () { modals.openOpenModModal(); });
      if (byId('btnEmptyNewMod')) byId('btnEmptyNewMod').addEventListener('click', function () { modals.openNewModModal(); });
      return;
    }

    var hasModJson = state.files.some(function (f) { return f.path.toLowerCase() === 'mod.json'; });
    host.innerHTML =
      '<div class="df-empty-ws-head">' +
        ws.toneIcon('package', 'gold') +
        '<h2 class="df-empty-ws-title">' + escapeHtml(state.modName || 'Untitled Mod') + '</h2>' +
      '</div>' +
      '<div class="df-empty-ws-path">' + escapeHtml(state.modDir) + '</div>' +
      '<p class="df-empty-ws-sub">Select an asset from Assets or a file from Files on the left to begin editing, add a new declaration or script to this mod, or open the Play Sandbox.</p>' +
      '<div class="df-empty-ws-actions">' +
        '<button type="button" class="btn st-btn primary" id="btnEmptyAddToMod">Add to Mod...</button>' +
        (hasModJson ? '<button type="button" class="btn st-btn" id="btnEmptyOpenModJson">Open mod.json</button>' : '') +
        '<button type="button" class="btn st-btn" id="btnEmptyPlaySandbox">Play Sandbox</button>' +
      '</div>' +
      '<div class="df-empty-ws-shortcuts">' +
        '<div class="df-empty-ws-sc-row"><span>Add declaration, script, or room</span><kbd class="df-kbd">Ctrl+N</kbd></div>' +
        '<div class="df-empty-ws-sc-row"><span>Quick-open file or command</span><kbd class="df-kbd">Ctrl+K</kbd></div>' +
        '<div class="df-empty-ws-sc-row"><span>Play Sandbox &amp; Co-op check</span><kbd class="df-kbd">F5</kbd></div>' +
      '</div>';
    if (byId('btnEmptyAddToMod')) byId('btnEmptyAddToMod').addEventListener('click', function () { modals.openAddToModModal(); });
    if (byId('btnEmptyOpenModJson')) byId('btnEmptyOpenModJson').addEventListener('click', function () { openProjectFile('mod.json'); });
    if (byId('btnEmptyPlaySandbox')) byId('btnEmptyPlaySandbox').addEventListener('click', function () { openSandboxTab(false); });
  }

  function renderModOverviewStage(tab) {
    var pane = byId('modOverviewPane');
    if (!pane || !tab) return;
    var parsed = {};
    try { parsed = JSON.parse(tab.content || '{}') || {}; } catch (e) { parsed = {}; }
    var sp = (parsed && typeof parsed['snapmap-plus'] === 'object' && parsed['snapmap-plus']) ? parsed['snapmap-plus'] : {};
    var saltVal = sp.salt || state.modSalt || '';
    var otherFiles = state.files.filter(function (f) { return f.path.toLowerCase() !== 'mod.json'; });

    var fileRows = otherFiles.slice(0, 40).map(function (f) {
      var vis = ws.fileVisual(f.path, f.category);
      return '<div class="st-list-row df-stage-file-row" data-ov-open="' + escapeHtml(f.path) + '" role="button" tabindex="0">' +
        '<div class="df-stage-file-row-left">' +
          ws.toneIcon(vis.icon, vis.tone) +
          '<span class="mono" style="font-size:11.5px;">' + escapeHtml(f.path) + '</span>' +
        '</div>' +
        '<span class="st-note">Open</span>' +
      '</div>';
    }).join('');
    if (!fileRows) {
      fileRows = '<div class="st-list-row"><span class="st-note">No declarations, scripts, or cooked assets in this mod yet. Click Add to Mod to create your first file.</span></div>';
    }

    pane.innerHTML =
      '<div class="df-stage-doc-wrap">' +
        '<div class="df-stage-doc-head">' +
          '<div>' +
            '<h2 class="df-stage-doc-title">' + escapeHtml(parsed.name || state.modName || 'Mod Manifest') + '</h2>' +
            '<p class="df-stage-doc-sub">Format-2 standalone mod manifest (<code>mod.json</code>) &middot; ' + escapeHtml(state.modDir || '') + '</p>' +
          '</div>' +
          '<div class="df-stage-doc-bar">' +
            '<button type="button" class="btn st-btn" id="btnOvAddAsset">Add to Mod...</button>' +
            '<button type="button" class="btn st-btn" id="btnOvVerify">Verify Mod</button>' +
            '<button type="button" class="btn st-btn" id="btnOvSandbox">Play Sandbox</button>' +
            '<button type="button" class="btn st-btn primary" id="btnOvSaveManifest">Save Manifest</button>' +
          '</div>' +
        '</div>' +
        '<div class="st-section">' +
          '<div class="st-section-head"><h3 class="st-section-title">Mod Identity</h3><span class="st-note mono">ID: ' + escapeHtml(saltVal || 'auto') + '</span></div>' +
          '<div class="df-grid-2">' +
            '<div class="df-form-group"><label for="ovModName">Display Name</label><input type="text" id="ovModName" value="' + escapeHtml(parsed.name || '') + '" placeholder="Mod display title"></div>' +
            '<div class="df-form-group"><label for="ovModAuthor">Author</label><input type="text" id="ovModAuthor" value="' + escapeHtml(parsed.author || '') + '" placeholder="Creator name"></div>' +
          '</div>' +
          '<div class="df-grid-2" style="margin-top:8px;">' +
            '<div class="df-form-group"><label for="ovModVersion">Version</label><input type="text" id="ovModVersion" class="mono" value="' + escapeHtml(parsed.version || '1.0.0') + '" placeholder="1.0.0"></div>' +
            '<div class="df-form-group"><label for="ovModDesc">Summary</label><input type="text" id="ovModDesc" value="' + escapeHtml(parsed.description || '') + '" placeholder="Concise summary of what this mod adds"></div>' +
          '</div>' +
        '</div>' +
        '<div class="st-section">' +
          '<div class="st-section-head"><h3 class="st-section-title">Files in Mod</h3><span class="st-note">' + otherFiles.length + (otherFiles.length === 1 ? ' file' : ' files') + '</span></div>' +
          '<div class="st-list">' + fileRows + '</div>' +
        '</div>' +
      '</div>';

    if (byId('btnOvAddAsset')) byId('btnOvAddAsset').addEventListener('click', function () { modals.openAddToModModal(); });
    if (byId('btnOvVerify')) byId('btnOvVerify').addEventListener('click', runVerify);
    if (byId('btnOvSandbox')) byId('btnOvSandbox').addEventListener('click', function () { openSandboxTab(false); });
    if (byId('btnOvSaveManifest')) {
      byId('btnOvSaveManifest').addEventListener('click', function () {
        var nextObj = {};
        try { nextObj = JSON.parse(tab.content || '{}') || {}; } catch (e) { nextObj = {}; }
        nextObj.name = (byId('ovModName').value || '').trim() || 'Untitled Mod';
        nextObj.author = (byId('ovModAuthor').value || '').trim() || 'Creator';
        nextObj.version = (byId('ovModVersion').value || '').trim() || '1.0.0';
        var dVal = (byId('ovModDesc').value || '').trim();
        if (dVal) nextObj.description = dVal; else delete nextObj.description;
        if (!nextObj['snapmap-plus']) nextObj['snapmap-plus'] = { format: 2, salt: saltVal || 'mod00001' };
        var formatted = JSON.stringify(nextObj, null, 2) + '\n';
        tab.content = formatted;
        tab.savedContent = formatted;
        var ta = byId('codeTextarea');
        if (ta) ta.value = formatted;
        if (codeIntel) codeIntel.setDocument('mod.json', formatted, { category: 'json', editable: true });
        post({ cmd: 'saveFile', relPath: 'mod.json', content: formatted });
      });
    }
    var openRows = pane.querySelectorAll('[data-ov-open]');
    for (var i = 0; i < openRows.length; i++) {
      openRows[i].addEventListener('click', function () {
        openProjectFile(this.getAttribute('data-ov-open'));
      });
    }
  }

  function renderSandboxStage() {
    var pane = byId('sandboxStagePane');
    if (!pane) return;
    var scripts = state.files.filter(function (f) { return /\.lua$/i.test(f.path); });
    var entities = state.files.filter(function (f) { return /^(entities|weapons|player)\/.*\.decl$/i.test(f.path); });
    var worlds = state.files.filter(function (f) { return /(\.map|\.world\.json|^map-modules\/)/i.test(f.path); });
    var materials = state.files.filter(function (f) { return /^(materials|effects|environments|sounds)\/.*\.decl$/i.test(f.path); });
    var sr = state.lastSimResult;
    var vr = state.lastVerify;

    var statusVal = state.simRunning ? 'Running...' : (sr ? (sr.ok ? 'PASS' : 'FAIL') : 'Ready');
    var statusCls = state.simRunning ? 'warn' : (sr ? (sr.ok ? 'ok' : 'err') : '');
    var ticksVal = sr ? ((sr.ticks || 0) + ' ticks (' + Number(sr.elapsedMs || 0).toFixed(1) + ' ms)') : (state.simTicksChoice + ' ticks');
    var scriptsVal = sr ? ((sr.scriptsLoaded || 0) + ' scripts / ' + (sr.messagesSent || 0) + ' net msgs') : (scripts.length + ' scripts in mod');
    var coopVal = sr ? ((sr.desyncFaults || 0) + ' desync / ' + (sr.cheatGuardFaults || 0) + ' cheat-guard') : 'Host + Guest peer';
    var coopCls = sr ? (((sr.desyncFaults || 0) + (sr.cheatGuardFaults || 0) === 0) ? 'ok' : 'err') : '';

    var invItems = entities.concat(scripts).concat(worlds).concat(materials);
    var invHtml = invItems.slice(0, 24).map(function (f) {
      var vis = ws.fileVisual(f.path, f.category);
      return '<div class="st-list-row df-stage-file-row" data-sbx-open="' + escapeHtml(f.path) + '" role="button" tabindex="0">' +
        '<div class="df-stage-file-row-left">' +
          ws.toneIcon(vis.icon, vis.tone) +
          '<span class="mono" style="font-size:11.5px;">' + escapeHtml(f.path) + '</span>' +
        '</div>' +
        '<span class="st-note">Inspect</span>' +
      '</div>';
    }).join('');
    if (!invHtml) {
      invHtml = '<div class="st-list-row"><span class="st-note">This mod has no entities, scripts, or rooms to simulate yet. Use Add to Mod to create content first.</span></div>';
    }

    var diagHtml = '';
    var diags = (vr && Array.isArray(vr.diagnostics)) ? vr.diagnostics : [];
    if (sr && !sr.ok && sr.error) {
      diagHtml += '<div class="st-list-row"><span class="st-note" style="color:var(--dangerText);">' + escapeHtml(sr.error) + '</span></div>';
    }
    for (var di = 0; di < Math.min(diags.length, 15); di++) {
      var d = diags[di];
      var loc = (d.file || 'mod.json') + (d.line > 0 ? (':' + d.line) : '');
      diagHtml += '<div class="st-list-row">' +
        '<span style="flex:1 1 auto;">' + escapeHtml(d.message || '') + '</span>' +
        '<button type="button" class="st-link mono" data-sbx-file="' + escapeHtml(d.file || '') + '" data-sbx-line="' + (d.line || 1) + '">' + escapeHtml(loc) + '</button>' +
      '</div>';
    }
    if (!diagHtml) {
      diagHtml = '<div class="st-list-row"><span class="st-note">' +
        (sr ? 'Zero Host/Guest co-op desyncs or cheat-guard faults across ' + (sr.ticks || 0) + ' simulated ticks.' : 'Click Run Simulation (F5) to execute deterministic Host + Co-op Guest peer verification on the active mod.') +
      '</span></div>';
    }

    pane.innerHTML =
      '<div class="df-stage-doc-wrap">' +
        '<div class="df-stage-doc-head">' +
          '<div>' +
            '<h2 class="df-stage-doc-title">Play Sandbox &amp; Co-op Verification</h2>' +
            '<p class="df-stage-doc-sub">Simulates only the real scripts and declarations in <strong>' + escapeHtml(state.modName || 'active mod') + '</strong> across Host and Co-op Guest peers.</p>' +
          '</div>' +
          '<div class="df-stage-doc-bar">' +
            '<select id="sbxTicksSelect" class="df-tool-select" aria-label="Simulation duration">' +
              '<option value="60"' + (state.simTicksChoice === 60 ? ' selected' : '') + '>60 Ticks (1s)</option>' +
              '<option value="300"' + (state.simTicksChoice === 300 ? ' selected' : '') + '>300 Ticks (5s)</option>' +
              '<option value="600"' + (state.simTicksChoice === 600 ? ' selected' : '') + '>600 Ticks (10s)</option>' +
            '</select>' +
            '<button type="button" class="btn st-btn" id="btnSbxVerify">Verify 7 Layers</button>' +
            '<button type="button" class="btn st-btn" id="btnSbxRawmap" title="Synthesize ephemeral SnapMap test chamber (.rawmap)">Build Test Chamber</button>' +
            '<button type="button" class="btn st-btn primary" id="btnRunOfflineSim">' + (state.simRunning ? 'Running...' : 'Run Simulation') + '</button>' +
          '</div>' +
        '</div>' +
        '<div class="df-sbx-metrics">' +
          '<div class="df-sbx-metric"><span class="df-sbx-metric-lbl">Simulation Status</span><span class="df-sbx-metric-val ' + statusCls + '" id="simSummaryBody">' + escapeHtml(statusVal) + '</span></div>' +
          '<div class="df-sbx-metric"><span class="df-sbx-metric-lbl">Duration</span><span class="df-sbx-metric-val">' + escapeHtml(ticksVal) + '</span></div>' +
          '<div class="df-sbx-metric"><span class="df-sbx-metric-lbl">Loaded Runtime</span><span class="df-sbx-metric-val" id="simMetricsBody">' + escapeHtml(scriptsVal) + '</span></div>' +
          '<div class="df-sbx-metric"><span class="df-sbx-metric-lbl">Co-op &amp; Cheat-Guard</span><span class="df-sbx-metric-val ' + coopCls + '">' + escapeHtml(coopVal) + '</span></div>' +
        '</div>' +
        '<div class="st-section">' +
          '<div class="st-section-head"><h3 class="st-section-title">Simulation &amp; Build-Check Findings</h3></div>' +
          '<div class="st-list">' + diagHtml + '</div>' +
        '</div>' +
        '<div class="st-section">' +
          '<div class="st-section-head"><h3 class="st-section-title">Active Mod Content Under Test</h3><span class="st-note">' + entities.length + ' entities &middot; ' + scripts.length + ' scripts &middot; ' + worlds.length + ' rooms</span></div>' +
          '<div class="st-list">' + invHtml + '</div>' +
        '</div>' +
      '</div>';

    var ticksSel = byId('sbxTicksSelect');
    if (ticksSel) {
      ticksSel.addEventListener('change', function () {
        state.simTicksChoice = parseInt(this.value, 10) || 300;
      });
    }
    if (byId('btnRunOfflineSim')) {
      byId('btnRunOfflineSim').addEventListener('click', function () {
        runOfflineSim(state.simTicksChoice);
      });
    }
    if (byId('btnSbxVerify')) byId('btnSbxVerify').addEventListener('click', runVerify);
    if (byId('btnSbxRawmap')) byId('btnSbxRawmap').addEventListener('click', function () { post({ cmd: 'synthesizeSandbox', preset: 'auto' }); });

    var openNodes = pane.querySelectorAll('[data-sbx-open]');
    for (var i = 0; i < openNodes.length; i++) {
      openNodes[i].addEventListener('click', function () {
        openProjectFile(this.getAttribute('data-sbx-open'));
      });
    }
    var jumpNodes = pane.querySelectorAll('[data-sbx-file]');
    for (var j = 0; j < jumpNodes.length; j++) {
      jumpNodes[j].addEventListener('click', function () {
        var f = this.getAttribute('data-sbx-file');
        var ln = parseInt(this.getAttribute('data-sbx-line') || '1', 10);
        if (f) selectCodeLines(f, ln, ln);
      });
    }
  }

  function renderDocTabstrip() {
    var bar = byId('docTabstripBar');
    var host = byId('docTabstrip');
    if (!bar || !host) return;
    if (state.openTabs.length === 0) {
      bar.hidden = true;
      host.innerHTML = '';
      return;
    }
    bar.hidden = false;
    var html = '';
    for (var i = 0; i < state.openTabs.length; i++) {
      var t = state.openTabs[i];
      var on = (t.id === state.activeTabId);
      var vis = (t.kind === 'sandbox')
        ? { icon: 'play', tone: 'teal' }
        : (t.kind === 'unit' ? unitVisual({ root: t.unitRoot, group: t.unitGroup, domain: t.domain }) : ws.fileVisual(t.relPath, t.category));
      html += '<div class="df-doc-tab' + (on ? ' active' : '') + '" role="tab" tabindex="' + (on ? '0' : '-1') +
        '" aria-selected="' + (on ? 'true' : 'false') + '" data-tab-id="' + escapeHtml(t.id) + '" title="' + escapeHtml(t.relPath || t.title) + '">' +
        ws.toneIcon(vis.icon, vis.tone) +
        (t.tag ? ('<span class="df-doc-tab-tag">' + escapeHtml(t.tag) + '</span>') : '') +
        '<span class="df-doc-tab-title">' + escapeHtml(t.title) + '</span>' +
        (t.dirty ? '<span class="df-doc-tab-dirty" title="Unsaved changes"></span>' : '') +
        '<button type="button" class="df-doc-tab-close" data-close-tab="' + escapeHtml(t.id) + '" title="Close tab (Ctrl+W)" aria-label="Close ' + escapeHtml(t.title) + '">' +
          ws.iconSvg('x') +
        '</button>' +
      '</div>';
    }
    host.innerHTML = html;

    var act = getActiveTab();
    var seg = byId('docViewModeSeg');
    var bVis = byId('btnModeVisual');
    var bSpl = byId('btnModeSplit');
    var bCod = byId('btnModeCode');
    var bPeek = byId('btnPeekCompiled');
    var bCopyOvr = byId('btnCopyStockOverride');

    if (seg && act) {
      if (act.kind === 'sandbox' || act.kind === 'compiled' || act.kind === 'stock' || !act.supportsVisual) {
        seg.hidden = true;
      } else {
        seg.hidden = false;
        if (bVis) {
          bVis.textContent = (act.domain === 'manifest') ? 'Overview' : 'Visual';
          bVis.classList.toggle('active', act.viewMode === 'visual');
        }
        if (bSpl) {
          bSpl.hidden = !act.supportsSplit;
          bSpl.classList.toggle('active', act.viewMode === 'split');
        }
        if (bCod) {
          bCod.classList.toggle('active', act.viewMode === 'code');
        }
      }
    }
    if (bPeek) {
      bPeek.hidden = !(act && (act.kind === 'file' || act.kind === 'unit') && act.editable && /\.decl$/i.test(act.relPath || ''));
    }
    if (bCopyOvr) {
      bCopyOvr.hidden = !(act && act.kind === 'stock' && act.stockMeta && act.stockMeta.canOverride && state.modDir);
    }
  }

  function syncWorkspaceStageLayout() {
    var emptyEl = byId('emptyWorkspaceState');
    var stageHost = byId('stageSplitHost');
    var visHost = byId('visualStageHost');
    var ovPane = byId('modOverviewPane');
    var sbxPane = byId('sandboxStagePane');
    var vpPanel = byId('viewportPanel');
    var splitR = byId('splitRight');
    var edPanel = byId('editorPanel');
    var subVisualBtn = byId('subTabVisual');

    renderDocTabstrip();

    var act = getActiveTab();
    if (!act) {
      if (emptyEl) emptyEl.hidden = false;
      if (visHost) visHost.hidden = true;
      if (splitR) splitR.hidden = true;
      if (edPanel) edPanel.hidden = true;
      if (stageHost) stageHost.classList.remove('df-mode-code');
      renderEmptyWorkspaceState();
      return;
    }

    if (emptyEl) emptyEl.hidden = true;
    var vm = act.viewMode || 'code';
    var allow3dStage = layout.getState().viewport !== false;

    if (act.kind === 'sandbox') {
      if (stageHost) stageHost.classList.remove('df-mode-code');
      if (visHost) visHost.hidden = false;
      if (ovPane) ovPane.hidden = true;
      if (sbxPane) sbxPane.hidden = false;
      if (vpPanel) vpPanel.hidden = true;
      if (splitR) splitR.hidden = true;
      if (edPanel) edPanel.hidden = true;
      renderSandboxStage();
      return;
    }

    if (act.domain === 'manifest' && vm === 'visual') {
      if (stageHost) stageHost.classList.remove('df-mode-code');
      if (visHost) visHost.hidden = false;
      if (ovPane) ovPane.hidden = false;
      if (sbxPane) sbxPane.hidden = true;
      if (vpPanel) vpPanel.hidden = true;
      if (splitR) splitR.hidden = true;
      if (edPanel) edPanel.hidden = true;
      renderModOverviewStage(act);
      return;
    }

    if (act.domain === 'lua' && vm === 'visual') {
      if (stageHost) stageHost.classList.add('df-mode-code');
      if (visHost) visHost.hidden = true;
      if (splitR) splitR.hidden = true;
      if (edPanel) edPanel.hidden = false;
      if (subVisualBtn) subVisualBtn.hidden = true;
      if (state.activeSubTab !== 'logic') switchSubTab('logic');
      return;
    }

    var showLeftVisual = (vm === 'visual' || vm === 'split') && act.supportsVisual && allow3dStage;
    var showRightEditor = true;
    if (stageHost) stageHost.classList.toggle('df-mode-code', !showLeftVisual);
    if (visHost) visHost.hidden = !showLeftVisual;
    if (ovPane) ovPane.hidden = true;
    if (sbxPane) sbxPane.hidden = true;
    if (vpPanel) vpPanel.hidden = !showLeftVisual;
    if (splitR) splitR.hidden = !(showLeftVisual && showRightEditor);
    if (edPanel) edPanel.hidden = !showRightEditor;
    if (subVisualBtn) subVisualBtn.hidden = !(act.supportsVisual && act.domain !== 'manifest' && act.domain !== 'lua');

    if (showLeftVisual) {
      if (act.domain === 'world') {
        viewport.setWorldActive(true);
      } else {
        viewport.setWorldActive(false);
      }
      viewport.requestFrame();
    }
  }

  function viewportSubjectForTab(tab) {
    if (!tab) return '';
    if (tab.kind === 'unit') {
      return tab.modelFile || tab.primaryFile || tab.relPath || '';
    }
    return tab.relPath || '';
  }

  function applyCachedMemberToUnitTab(tab, relLower) {
    if (!tab || tab.kind !== 'unit' || !tab.memberBuffers || !tab.memberBuffers[relLower]) return false;
    var mb = tab.memberBuffers[relLower];
    tab.relPath = mb.relPath;
    tab.category = mb.category || 'text';
    tab.editable = !!mb.editable;
    tab.binaryFormat = mb.binaryFormat || '';
    tab.hexPreview = mb.hexPreview || '';
    tab.fileSize = mb.fileSize || 0;
    tab.savedContent = mb.savedContent || '';
    tab.content = mb.content != null ? mb.content : tab.savedContent;
    tab.cstFields = Array.isArray(mb.cstFields) ? mb.cstFields.slice() : [];
    tab.selStart = mb.selStart || 0;
    tab.selEnd = mb.selEnd || 0;
    tab.scrollTop = mb.scrollTop || 0;
    tab.dirty = !!mb.dirty || anyUnitMemberDirty(tab);
    return true;
  }

  function activateTab(tabId) {
    var next = findTab(tabId);
    if (!next) return;
    if (state.activeTabId && state.activeTabId !== next.id) {
      saveActiveTabBufferState();
    }
    if (typeof tabId === 'string' && tabId.indexOf('file:') === 0 && next.kind === 'unit') {
      var wantRelLow = tabId.slice(5).toLowerCase();
      if (next.relPath && next.relPath.toLowerCase() !== wantRelLow && next.memberBuffers && next.memberBuffers[wantRelLow]) {
        saveActiveTabBufferState();
        applyCachedMemberToUnitTab(next, wantRelLow);
      }
    }
    state.activeTabId = next.id;

    if (next.kind === 'sandbox') {
      state.openRelPath = '';
      state.openEditable = false;
      state.dirty = false;
      renderBreadcrumb();
      renderAssetsTree();
      renderProjectTree();
      syncWorkspaceStageLayout();
      return;
    }

    state.openRelPath = next.relPath;
    state.openCategory = next.category || 'text';
    state.openEditable = !!next.editable;
    state.openBinaryFormat = next.binaryFormat || '';
    state.openHexPreview = next.hexPreview || '';
    state.openFileSize = next.fileSize || 0;
    state.savedContent = next.savedContent || '';
    var curMemberDirty = !!(next.editable && (next.content != null ? next.content : '') !== state.savedContent);
    state.dirty = curMemberDirty;
    state.cstFields = Array.isArray(next.cstFields) ? next.cstFields.slice() : [];
    state.activeDomain = (next.domain && DOMAIN_TITLES[next.domain]) ? next.domain : 'scene';
    state.matFxMode = next.matFxMode || 'material';
    state.visualInspector = null;

    var ta = byId('codeTextarea');
    if (ta) {
      ta.value = next.content != null ? next.content : state.savedContent;
      ta.readOnly = !state.openEditable;
    }

    syncEditorHeader();
    if (codeIntel) {
      codeIntel.setDocument(state.openRelPath, ta ? ta.value : state.savedContent, {
        category: state.openCategory,
        editable: state.openEditable,
        stockMeta: next.stockMeta || null,
        binaryFormat: state.openBinaryFormat,
        hexPreview: state.openHexPreview,
        byteSize: state.openFileSize
      });
      if (state.lastVerify && Array.isArray(state.lastVerify.diagnostics)) {
        codeIntel.setVerifyDiagnostics(state.lastVerify.diagnostics);
      }
    }
    if (ta && typeof next.selStart === 'number') {
      try {
        ta.setSelectionRange(next.selStart, next.selEnd || next.selStart);
        ta.scrollTop = next.scrollTop || 0;
      } catch (e) {}
    }

    var dot = byId('editorDirtyDot');
    var saveBtn = byId('btnSaveFile');
    if (dot) dot.hidden = !state.dirty;
    if (saveBtn) saveBtn.disabled = !state.openEditable || !state.openRelPath;

    mountCstTypedInspector(state.cstFields);
    renderAssetsTree();
    renderProjectTree();

    var desiredSub = next.subTab || ((next.viewMode === 'visual' && next.supportsVisual && next.domain !== 'manifest' && next.domain !== 'lua') ? 'visual' : 'code');
    if (next.viewMode === 'code' && desiredSub === 'visual') desiredSub = 'code';
    switchSubTab(desiredSub);
    syncWorkspaceStageLayout();

    if (next.domain === 'world' && (next.viewMode === 'visual' || next.viewMode === 'split')) {
      viewport.setWorldActive(true);
    } else if (next.viewMode === 'visual' || next.viewMode === 'split') {
      viewport.setTargetAsset(viewportSubjectForTab(next));
    }
    if (vscript && /\.lua$/i.test(state.openRelPath)) {
      vscript.onLuaOpened(state.openRelPath);
    }
    if (state.secondaryCode.open) {
      populateSecondaryCodeSelect(true);
      loadSecondaryCodeTarget(state.secondaryCode.target);
    }
  }

  function closeTab(tabId) {
    var idx = -1;
    for (var i = 0; i < state.openTabs.length; i++) {
      if (state.openTabs[i].id === tabId) { idx = i; break; }
    }
    if (idx < 0) return;
    var wasActive = (state.openTabs[idx].id === state.activeTabId);
    state.openTabs.splice(idx, 1);
    if (!state.openTabs.length) {
      state.activeTabId = '';
      state.openRelPath = '';
      state.openEditable = false;
      state.savedContent = '';
      state.dirty = false;
      state.cstFields = [];
      if (window.DoomforgeViewport && typeof window.DoomforgeViewport.setComposerOverlay === 'function') {
        window.DoomforgeViewport.setComposerOverlay('none', null);
      }
      viewport.setWorldActive(false);
      renderAssetsTree();
      renderProjectTree();
      renderBreadcrumb();
      syncWorkspaceStageLayout();
      return;
    }
    if (wasActive) {
      var nextIdx = Math.min(idx, state.openTabs.length - 1);
      activateTab(state.openTabs[nextIdx].id);
    } else {
      renderDocTabstrip();
    }
  }

  function setTabViewMode(mode) {
    var act = getActiveTab();
    if (!act || act.kind === 'sandbox') return;
    var nextMode = (mode === 'visual' || mode === 'split' || mode === 'code') ? mode : 'code';
    if (nextMode === 'visual' && !act.supportsVisual) nextMode = 'code';
    if (nextMode === 'split' && !act.supportsSplit) nextMode = (act.supportsVisual ? 'visual' : 'code');
    saveActiveTabBufferState();
    act.viewMode = nextMode;
    if (nextMode === 'visual') {
      if (act.domain === 'lua') switchSubTab('logic');
      else if (act.domain !== 'manifest') switchSubTab('visual');
    } else if (nextMode === 'code') {
      if (state.activeSubTab === 'visual') switchSubTab('code');
    } else if (nextMode === 'split') {
      if (state.activeSubTab === 'visual') switchSubTab('code');
    }
    syncWorkspaceStageLayout();
    if (nextMode !== 'code') {
      if (act.domain === 'world') viewport.setWorldActive(true);
      else viewport.setTargetAsset(viewportSubjectForTab(act));
    }
  }

  function createOrUpdateUnitTabFromMsg(unit, msg) {
    var rootStr = String(unit.root || unit.id || '');
    var tabId = 'unit:' + rootStr.toLowerCase();
    var rel = normalizeTreePath(msg.relPath || unit.primaryFile || '');
    var relLow = rel.toLowerCase();
    var content = msg.content != null ? String(msg.content) : '';
    var cat = msg.category || 'text';
    var primDom = inferTabDomain(unit.primaryFile || rel, content, cat);
    var uDom = (unit.domain && unit.domain !== 'scene') ? unit.domain : primDom.domain;
    var supVis = (uDom !== 'scene');
    var supSplit = (uDom !== 'scene' && uDom !== 'manifest' && uDom !== 'lua');

    var tab = findExactTab(tabId);
    if (!tab && unit.primaryFile) {
      var wantPrimLow = normalizeTreePath(unit.primaryFile).toLowerCase();
      for (var pti = 0; pti < state.openTabs.length; pti++) {
        if (state.openTabs[pti].kind === 'unit' &&
            normalizeTreePath(state.openTabs[pti].primaryFile || '').toLowerCase() === wantPrimLow) {
          tab = state.openTabs[pti];
          if (state.activeTabId === tab.id) state.activeTabId = tabId;
          tab.id = tabId;
          tab.unitRoot = rootStr;
          break;
        }
      }
    }
    saveActiveTabBufferState();
    if (!tab) {
      tab = {
        id: tabId,
        kind: 'unit',
        unitRoot: rootStr,
        unitKind: unit.kind || 'entity',
        unitGroup: unit.group || 'props',
        title: unit.title || rootStr,
        tag: '',
        primaryFile: normalizeTreePath(unit.primaryFile || rel),
        modelFile: normalizeTreePath(unit.modelFile || ''),
        members: Array.isArray(unit.members) ? unit.members.slice() : [],
        memberBuffers: Object.create(null),
        fileCount: unit.fileCount || (Array.isArray(unit.members) ? unit.members.length : 1),
        compiledCount: unit.compiledCount || unit.fileCount || 1,
        byteSize: unit.byteSize || 0,
        hash: unit.hash || '',
        pointerCount: unit.pointerCount || 0,
        relPath: rel,
        category: cat,
        editable: !!msg.editable,
        binaryFormat: msg.binaryFormat || '',
        hexPreview: msg.hexPreview || '',
        fileSize: typeof msg.size === 'number' ? msg.size : content.length,
        savedContent: content,
        content: content,
        dirty: false,
        cstFields: msg.cstFields || [],
        domain: uDom,
        matFxMode: primDom.matFxMode || 'material',
        supportsVisual: supVis,
        supportsSplit: supSplit,
        viewMode: 'code',
        subTab: 'code'
      };
      tab.viewMode = defaultViewModeForTab(tab);
      tab.subTab = (tab.viewMode === 'visual' && tab.supportsVisual && tab.domain !== 'manifest' && tab.domain !== 'lua') ? 'visual' : 'code';
      state.openTabs.push(tab);
    } else {
      tab.title = unit.title || tab.title;
      tab.unitKind = unit.kind || tab.unitKind;
      tab.unitGroup = unit.group || tab.unitGroup;
      tab.primaryFile = normalizeTreePath(unit.primaryFile || tab.primaryFile);
      tab.modelFile = normalizeTreePath(unit.modelFile || tab.modelFile);
      tab.members = Array.isArray(unit.members) ? unit.members.slice() : tab.members;
      tab.fileCount = unit.fileCount || tab.fileCount;
      tab.compiledCount = unit.compiledCount || tab.compiledCount || tab.fileCount;
      tab.byteSize = unit.byteSize || tab.byteSize;
      if (unit.hash) {
        tab.hash = unit.hash;
        tab.pointerCount = unit.pointerCount || 0;
      }
      tab.relPath = rel;
      tab.category = cat;
      tab.editable = !!msg.editable;
      tab.binaryFormat = msg.binaryFormat || '';
      tab.hexPreview = msg.hexPreview || '';
      tab.fileSize = typeof msg.size === 'number' ? msg.size : content.length;
      tab.savedContent = content;
      tab.content = content;
      tab.cstFields = msg.cstFields || [];
    }

    tab.memberBuffers[relLow] = {
      relPath: rel,
      category: cat,
      editable: !!msg.editable,
      binaryFormat: msg.binaryFormat || '',
      hexPreview: msg.hexPreview || '',
      fileSize: typeof msg.size === 'number' ? msg.size : content.length,
      savedContent: content,
      content: content,
      dirty: false,
      cstFields: Array.isArray(msg.cstFields) ? msg.cstFields.slice() : [],
      selStart: 0,
      selEnd: 0,
      scrollTop: 0
    };
    tab.dirty = anyUnitMemberDirty(tab);
    activateTab(tab.id);
    return tab;
  }

  function switchUnitTabMember(tab, memberRelPath) {
    if (!tab || tab.kind !== 'unit') return;
    var norm = normalizeTreePath(memberRelPath || tab.primaryFile || '');
    if (!norm) return;
    var normLow = norm.toLowerCase();
    saveActiveTabBufferState();
    if (tab.memberBuffers && tab.memberBuffers[normLow]) {
      applyCachedMemberToUnitTab(tab, normLow);
      activateTab(tab.id);
      return;
    }
    state.pendingUnitFileLoad = { tabId: tab.id, relPath: normLow };
    post({ cmd: 'readFile', relPath: norm });
  }

  function openUnitAssetTab(unit, focusMemberOpt) {
    if (!unit) return;
    var rootStr = String(unit.root || unit.id || '');
    var tabId = 'unit:' + rootStr.toLowerCase();
    var targetRel = normalizeTreePath(focusMemberOpt || unit.primaryFile ||
      (Array.isArray(unit.members) && unit.members.length > 0 ? unit.members[0].path : ''));
    var existing = findExactTab(tabId);
    if (!existing && unit.primaryFile) {
      var wantPLow = normalizeTreePath(unit.primaryFile).toLowerCase();
      for (var ei = 0; ei < state.openTabs.length; ei++) {
        if (state.openTabs[ei].kind === 'unit' &&
            normalizeTreePath(state.openTabs[ei].primaryFile || '').toLowerCase() === wantPLow) {
          existing = state.openTabs[ei];
          if (state.activeTabId === existing.id) state.activeTabId = tabId;
          existing.id = tabId;
          existing.unitRoot = rootStr;
          break;
        }
      }
    }
    if (existing) {
      existing.title = unit.title || existing.title;
      existing.unitKind = unit.kind || existing.unitKind;
      existing.unitGroup = unit.group || existing.unitGroup;
      existing.members = Array.isArray(unit.members) ? unit.members.slice() : existing.members;
      existing.fileCount = unit.fileCount || existing.members.length;
      existing.compiledCount = unit.compiledCount || existing.fileCount;
      existing.byteSize = unit.byteSize || existing.byteSize;
      existing.primaryFile = normalizeTreePath(unit.primaryFile || existing.primaryFile);
      existing.modelFile = normalizeTreePath(unit.modelFile || existing.modelFile);
      if (unit.hash) {
        existing.hash = unit.hash;
        existing.pointerCount = unit.pointerCount || 0;
      }
      if (!targetRel || (existing.relPath && existing.relPath.toLowerCase() === targetRel.toLowerCase())) {
        activateTab(existing.id);
      } else {
        switchUnitTabMember(existing, targetRel);
      }
      return;
    }
    if (!targetRel) return;
    var primDom = inferTabDomain(unit.primaryFile || targetRel, '', '');
    var uDom = (unit.domain && unit.domain !== 'scene') ? unit.domain : primDom.domain;
    var supVis = (uDom !== 'scene');
    var supSplit = (uDom !== 'scene' && uDom !== 'manifest' && uDom !== 'lua');
    saveActiveTabBufferState();
    var tab = {
      id: tabId,
      kind: 'unit',
      unitRoot: rootStr,
      unitKind: unit.kind || 'entity',
      unitGroup: unit.group || 'props',
      title: unit.title || rootStr,
      tag: '',
      primaryFile: normalizeTreePath(unit.primaryFile || targetRel),
      modelFile: normalizeTreePath(unit.modelFile || ''),
      members: Array.isArray(unit.members) ? unit.members.slice() : [],
      memberBuffers: Object.create(null),
      fileCount: unit.fileCount || (Array.isArray(unit.members) ? unit.members.length : 1),
      compiledCount: unit.compiledCount || unit.fileCount || 1,
      byteSize: unit.byteSize || 0,
      hash: unit.hash || '',
      pointerCount: unit.pointerCount || 0,
      relPath: targetRel,
      category: 'decl',
      editable: false,
      savedContent: '',
      content: '',
      dirty: false,
      cstFields: [],
      domain: uDom,
      matFxMode: primDom.matFxMode || 'material',
      supportsVisual: supVis,
      supportsSplit: supSplit,
      viewMode: 'code',
      subTab: 'code'
    };
    tab.viewMode = defaultViewModeForTab(tab);
    tab.subTab = (tab.viewMode === 'visual' && tab.supportsVisual && tab.domain !== 'manifest' && tab.domain !== 'lua') ? 'visual' : 'code';
    state.openTabs.push(tab);
    state.pendingUnitFileLoad = { tabId: tab.id, relPath: targetRel.toLowerCase() };
    post({ cmd: 'readFile', relPath: targetRel });
  }

  function upsertAndActivateFileTab(msg) {
    var rel = normalizeTreePath(msg.relPath || '');
    if (!rel) return;
    var id = 'file:' + rel.toLowerCase();
    var content = msg.content != null ? String(msg.content) : '';
    var cat = msg.category || 'text';
    var domInfo = inferTabDomain(rel, content, cat);
    var leaf = rel.slice(rel.lastIndexOf('/') + 1);
    var existing = findExactTab(id);
    if (existing) {
      existing.relPath = rel;
      existing.title = leaf;
      existing.category = cat;
      existing.editable = !!msg.editable;
      existing.binaryFormat = msg.binaryFormat || '';
      existing.hexPreview = msg.hexPreview || '';
      existing.fileSize = typeof msg.size === 'number' ? msg.size : content.length;
      existing.savedContent = content;
      existing.content = content;
      existing.dirty = false;
      existing.cstFields = msg.cstFields || [];
      existing.domain = domInfo.domain;
      existing.matFxMode = domInfo.matFxMode;
      existing.supportsVisual = domInfo.supportsVisual;
      existing.supportsSplit = domInfo.supportsSplit;
      activateTab(existing.id);
      return;
    }
    saveActiveTabBufferState();
    var tab = {
      id: id,
      kind: 'file',
      relPath: rel,
      title: leaf,
      tag: '',
      category: cat,
      editable: !!msg.editable,
      binaryFormat: msg.binaryFormat || '',
      hexPreview: msg.hexPreview || '',
      fileSize: typeof msg.size === 'number' ? msg.size : content.length,
      savedContent: content,
      content: content,
      dirty: false,
      cstFields: msg.cstFields || [],
      domain: domInfo.domain,
      matFxMode: domInfo.matFxMode,
      supportsVisual: domInfo.supportsVisual,
      supportsSplit: domInfo.supportsSplit,
      viewMode: 'code',
      subTab: 'code'
    };
    tab.viewMode = defaultViewModeForTab(tab);
    tab.subTab = (tab.viewMode === 'visual' && tab.supportsVisual && tab.domain !== 'manifest' && tab.domain !== 'lua') ? 'visual' : 'code';
    state.openTabs.push(tab);
    activateTab(tab.id);
  }

  function openStockTab(stockPath, previewText, stockMeta) {
    var sp = normalizeTreePath(stockPath || '');
    if (!sp) return;
    var id = 'stock:' + sp.toLowerCase();
    var leaf = sp.slice(sp.lastIndexOf('/') + 1);
    var existing = findTab(id);
    if (existing) {
      existing.savedContent = previewText;
      existing.content = previewText;
      existing.stockMeta = stockMeta;
      activateTab(id);
      return;
    }
    saveActiveTabBufferState();
    var tab = {
      id: id,
      kind: 'stock',
      relPath: sp,
      title: leaf,
      tag: 'Stock',
      category: 'decl',
      editable: false,
      savedContent: previewText,
      content: previewText,
      dirty: false,
      cstFields: [],
      stockMeta: stockMeta,
      domain: 'scene',
      matFxMode: 'material',
      supportsVisual: false,
      supportsSplit: false,
      viewMode: 'code',
      subTab: 'code'
    };
    state.openTabs.push(tab);
    activateTab(id);
  }

  function openCompiledTab(relPath, compiledText, engineReqPath) {
    var rp = normalizeTreePath(relPath || '');
    if (!rp) return;
    var id = 'compiled:' + rp.toLowerCase();
    var leaf = rp.slice(rp.lastIndexOf('/') + 1);
    var existing = findTab(id);
    if (existing) {
      existing.savedContent = compiledText;
      existing.content = compiledText;
      existing.engineRequestPath = engineReqPath || '';
      activateTab(id);
      return;
    }
    saveActiveTabBufferState();
    var tab = {
      id: id,
      kind: 'compiled',
      relPath: rp,
      title: leaf,
      tag: 'Compiled',
      category: 'decl',
      editable: false,
      savedContent: compiledText,
      content: compiledText,
      dirty: false,
      cstFields: [],
      engineRequestPath: engineReqPath || '',
      domain: 'scene',
      matFxMode: 'material',
      supportsVisual: false,
      supportsSplit: false,
      viewMode: 'code',
      subTab: 'code'
    };
    state.openTabs.push(tab);
    activateTab(id);
  }

  function openSandboxTab(autoRun) {
    var id = 'sandbox:__play__';
    var existing = findTab(id);
    if (!existing) {
      saveActiveTabBufferState();
      state.openTabs.push({
        id: id,
        kind: 'sandbox',
        relPath: '',
        title: 'Play Sandbox',
        tag: '',
        category: 'sandbox',
        editable: false,
        savedContent: '',
        content: '',
        dirty: false,
        cstFields: [],
        domain: 'sandbox',
        supportsVisual: true,
        supportsSplit: false,
        viewMode: 'visual',
        subTab: 'visual'
      });
    }
    activateTab(id);
    if (autoRun) {
      state.simRunning = true;
      renderSandboxStage();
      post({ cmd: 'runOfflineSim', ticks: state.simTicksChoice || 300 });
    }
  }

  function requestCompilePreview() {
    var act = getActiveTab();
    if (!act || !act.relPath || !/\.decl$/i.test(act.relPath)) {
      toast('Open a .decl tab first to peek its compiled engine declaration.', 'warn');
      return;
    }
    var txt = codeIntel ? codeIntel.getCanonicalText() : (byId('codeTextarea') ? byId('codeTextarea').value : act.content);
    post({ cmd: 'codeIntelCompilePreview', relPath: act.relPath, text: txt });
  }

  function viewGeneratedCodeInTab(relPath, fallbackText, categoryHint) {
    var rel = normalizeTreePath(relPath);
    if (!rel) return;
    var existsOnDisk = state.files.some(function (f) { return f.path.toLowerCase() === rel.toLowerCase(); });
    if (existsOnDisk && fallbackText == null) {
      var exact = rel;
      for (var i = 0; i < state.files.length; i++) {
        if (state.files[i].path.toLowerCase() === rel.toLowerCase()) { exact = state.files[i].path; break; }
      }
      openProjectFile(exact);
      return;
    }
    if (state.modDir && !state.headlessSmoke && !existsOnDisk && fallbackText != null && String(fallbackText).length > 0) {
      post({ cmd: 'createFile', relPath: rel, content: String(fallbackText) });
      return;
    }
    var cat = categoryHint || (/\.lua$/i.test(rel) ? 'lua' : (/\.json$/i.test(rel) ? 'json' : (/\.decl$/i.test(rel) ? 'decl' : 'text')));
    var txt = String(fallbackText == null ? '' : fallbackText);
    var id = 'preview:' + rel.toLowerCase();
    var leaf = rel.slice(rel.lastIndexOf('/') + 1);
    var existing = findTab(id);
    if (existing) {
      existing.savedContent = txt;
      existing.content = txt;
      existing.category = cat;
      activateTab(id);
      return;
    }
    saveActiveTabBufferState();
    state.openTabs.push({
      id: id,
      kind: 'compiled',
      relPath: rel,
      title: leaf,
      tag: 'Preview',
      category: cat,
      editable: false,
      savedContent: txt,
      content: txt,
      dirty: false,
      cstFields: [],
      domain: 'scene',
      matFxMode: 'material',
      supportsVisual: false,
      supportsSplit: false,
      viewMode: 'code',
      subTab: 'code'
    });
    activateTab(id);
  }

  function mountActiveWorkbench() {
    var wbMount = byId('workbenchMount');
    var matFxBar = byId('matFxModeBar');
    state.wbHostListener = null;
    if (!wbMount) return;

    var showMatFxSwitch = (state.activeDomain === 'material');
    if (matFxBar) {
      matFxBar.hidden = !showMatFxSwitch;
      if (showMatFxSwitch) {
        if (byId('btnMatFxMaterial')) byId('btnMatFxMaterial').classList.toggle('active', state.matFxMode === 'material');
        if (byId('btnMatFxParticles')) byId('btnMatFxParticles').classList.toggle('active', state.matFxMode === 'fx');
      }
    }

    if (state.activeDomain === 'scene') {
      wbMount.innerHTML =
        '<div class="empty-state" style="padding:36px 16px;">' +
          '<span class="empty-state-icon"><svg class="ui-icon"><use href="#icon-file-code"></use></svg></span>' +
          '<strong>Code &amp; Structured Properties</strong>' +
          '<p>This file uses the Code and Properties editors. Open an entity, weapon, material, sound, HUD, or room file for visual authoring tools.</p>' +
        '</div>';
      return;
    }

    var pendingView = state.pendingStudioView;
    state.pendingStudioView = null;
    var wbKey = (state.activeDomain === 'material') ? state.matFxMode : state.activeDomain;
    var wbs = window.DfWorkbenches || {};
    var wbMod = wbs[wbKey];
    if (wbMod && typeof wbMod.mount === 'function') {
      wbMount.innerHTML = '';
      var wbSlot = document.createElement('div');
      wbSlot.className = 'df-wb-slot';
      wbMount.appendChild(wbSlot);
      wbMod.mount(wbSlot, {
        initialView: pendingView,
        getModDir: function () { return state.modDir; },
        getOpenFile: function () { return state.openRelPath; },
        getOpenContent: function () {
          if (codeIntel) return codeIntel.getCanonicalText();
          var ta = byId('codeTextarea');
          return ta ? ta.value : state.savedContent;
        },
        getCstFields: function () { return state.cstFields; },
        hasFile: function (rel) {
          var n = String(rel || '').replace(/\\/g, '/').toLowerCase();
          return state.files.some(function (f) { return f.path.toLowerCase() === n; });
        },
        openFile: function (rel, fallbackText) {
          if (fallbackText != null) {
            viewGeneratedCodeInTab(rel, fallbackText);
            return;
          }
          openProjectFile(rel);
        },
        viewGeneratedCode: viewGeneratedCodeInTab,
        openAiStateMachine: function () {
          if (vscript) vscript.setMode('fsm');
          switchSubTab('logic');
        },
        post: post,
        callHost: function (payload, waitKind, timeoutMs) {
          var p = waitKind ? waitForKind(waitKind, timeoutMs || 260).catch(function () { return null; }) : Promise.resolve(null);
          post(payload);
          return p;
        },
        onHostMessage: function (fn) {
          state.wbHostListener = (typeof fn === 'function') ? fn : null;
        },
        setCameraView: function (viewName) {
          return viewport ? viewport.setCameraView(viewName) : Promise.resolve(null);
        },
        getCameraView: function () {
          return viewport ? viewport.getStats().camView : 'perspective';
        },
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
    }
  }

  async function openStudioTabForDomain(domain, studioView, matFxOpt) {
    var dom = domain || 'scene';
    if (dom === 'scene') {
      var cur0 = getActiveTab();
      if (cur0) {
        setTabViewMode('code');
        switchSubTab('code');
      }
      return;
    }
    if (matFxOpt) state.matFxMode = matFxOpt;
    if (studioView) state.pendingStudioView = studioView;

    var matchTab = null;
    var act = getActiveTab();
    if (act && act.domain === dom && (act.kind === 'file' || act.kind === 'unit')) {
      matchTab = act;
    }
    if (!matchTab) {
      for (var ti = 0; ti < state.openTabs.length; ti++) {
        if (state.openTabs[ti].domain === dom && (state.openTabs[ti].kind === 'file' || state.openTabs[ti].kind === 'unit')) {
          matchTab = state.openTabs[ti];
          break;
        }
      }
    }
    if (!matchTab) {
      for (var fi = 0; fi < state.files.length; fi++) {
        var cand = state.files[fi];
        var inf = inferTabDomain(cand.path, '', cand.category);
        if (inf.domain === dom) {
          var loadP = waitForKind('fileLoaded', 4000).catch(function () { return null; });
          post({ cmd: 'readFile', relPath: cand.path });
          await loadP;
          matchTab = getActiveTab();
          break;
        }
      }
    }
    if (!matchTab) {
      var wbId = 'studio:' + dom;
      matchTab = findTab(wbId);
      if (!matchTab) {
        saveActiveTabBufferState();
        matchTab = {
          id: wbId,
          kind: 'file',
          relPath: '',
          title: DOMAIN_TITLES[dom] || 'Studio',
          tag: '',
          category: 'decl',
          editable: false,
          savedContent: '',
          content: '',
          dirty: false,
          cstFields: [],
          domain: dom,
          matFxMode: matFxOpt || state.matFxMode || 'material',
          supportsVisual: true,
          supportsSplit: true,
          viewMode: 'visual',
          subTab: 'visual'
        };
        state.openTabs.push(matchTab);
      }
    }
    if (matFxOpt) matchTab.matFxMode = matFxOpt;
    matchTab.domain = dom;
    matchTab.supportsVisual = true;
    matchTab.viewMode = 'visual';
    matchTab.subTab = 'visual';
    activateTab(matchTab.id);
    switchSubTab('visual');
  }
  window.DfIdeOpenStudioTab = openStudioTabForDomain;

  function switchDomainWorkbench(domain) {
    return openStudioTabForDomain(domain, state.pendingStudioView, (domain === 'material') ? state.matFxMode : '');
  }

  function saveOpenFile() {
    var act = getActiveTab();
    if (!state.openEditable || !state.openRelPath) return;
    var ta = byId('codeTextarea');
    if (!ta) return;
    var canonContent = codeIntel ? codeIntel.getCanonicalText() : ta.value;
    if (act && act.kind === 'unit') {
      saveActiveTabBufferState();
      var savedAny = false;
      for (var k in act.memberBuffers) {
        var mb = act.memberBuffers[k];
        if (mb && mb.editable && mb.dirty) {
          mb.savedContent = mb.content;
          mb.dirty = false;
          savedAny = true;
          post({ cmd: 'saveFile', relPath: mb.relPath, content: mb.content });
        }
      }
      if (!savedAny) {
        act.content = canonContent;
        act.savedContent = canonContent;
        var curLow = normalizeTreePath(state.openRelPath).toLowerCase();
        if (act.memberBuffers[curLow]) {
          act.memberBuffers[curLow].content = canonContent;
          act.memberBuffers[curLow].savedContent = canonContent;
          act.memberBuffers[curLow].dirty = false;
        }
        post({ cmd: 'saveFile', relPath: state.openRelPath, content: canonContent });
      }
      act.dirty = false;
      renderUnitMemberBar();
      return;
    }
    if (act) {
      act.content = canonContent;
      act.savedContent = canonContent;
    }
    post({
      cmd: 'saveFile',
      relPath: state.openRelPath,
      content: canonContent
    });
  }

  /* -------------------------------------------------------------------------
   * Flush Split-Pane Layout + Ctrl+K Command Palette
   * ------------------------------------------------------------------------- */
  var layout = ws.createLayout({
    root: byId('ideRoot'),
    byId: byId,
    onChange: function () {
      syncWorkspaceStageLayout();
      viewport.requestFrame();
    }
  });

  function runVerify() {
    post({ cmd: 'runVerify', checkCoop: state.coopSimEnabled });
  }

  function toggleBottomDock() {
    setProblemsExpanded(!state.problemsExpanded);
  }

  function promptNewFile() {
    modals.openPathPrompt('New Empty File', 'Relative path inside mod (e.g. entities/custom_demon.decl)', 'entities/new_asset.decl', '', function (rel) {
      var starter = /\.lua$/i.test(rel) ? 'api = 1\n\non.map_start(function()\nend)\n' : '{\n}\n';
      post({ cmd: 'createFile', relPath: rel, content: starter });
    });
  }

  function paletteItems() {
    var items = [];
    function add(group, label, icon, tone, run, extra) {
      var it = { group: group, label: label, icon: icon, tone: tone, run: run };
      if (extra) for (var k in extra) it[k] = extra[k];
      items.push(it);
    }
    add('Commands', 'Add to Mod...', 'plus', 'blue', function () { modals.openAddToModModal(); }, { hint: 'Ctrl+N', suggested: true, keywords: 'new create weapon enemy demon hud world material fx sound lua' });
    add('Commands', 'Play Sandbox', 'play', 'teal', function () { openSandboxTab(false); }, { hint: 'F5', suggested: true, keywords: 'simulate host client lua coop sandbox test' });
    add('Commands', 'Verify Mod', 'circle-check', 'green', runVerify, { hint: 'Ctrl+Shift+B', suggested: true, keywords: 'build check audit test' });
    add('Commands', 'Peek Compiled Engine Decl', 'eye', 'violet', requestCompilePreview, { hint: 'Ctrl+Shift+P', suggested: true, keywords: 'compiled sdk look preview engine decl' });
    add('Commands', 'Close Active Tab', 'x', 'muted', function () { if (state.activeTabId) closeTab(state.activeTabId); }, { hint: 'Ctrl+W', keywords: 'close document tab' });
    add('Commands', 'Save Mod As...', 'folder-plus', 'gold', function () { modals.openSaveModAsModal(); }, { hint: 'Ctrl+Shift+S', keywords: 'export copy folder clean' });
    add('Commands', 'Open Mod Folder', 'folder-open', 'gold', function () { post({ cmd: 'openModFolder' }); }, { keywords: 'explorer directory disk' });
    add('Commands', 'Import Asset...', 'download', 'blue', function () { modals.openImportAssetModal(); }, { suggested: true, keywords: 'dcc glb fbx obj map wav png ttf doom 2016' });
    add('Commands', 'New Empty File...', 'file-code', 'blue', promptNewFile, { keywords: 'create raw path decl lua' });
    add('Commands', 'Open Mod...', 'folder-open', 'gold', function () { modals.openOpenModModal(); }, { suggested: true, keywords: 'switch workspace project' });
    add('Commands', 'New Mod...', 'folder-plus', 'gold', function () { modals.openNewModModal(); }, { keywords: 'create workspace template' });
    add('Commands', 'Synthesize Sandbox Test Arena', 'play', 'module', function () { post({ cmd: 'synthesizeSandbox', preset: 'auto' }); }, { keywords: 'test chamber rawmap arena sandbox' });
    add('Commands', 'Save File', 'save', 'blue', saveOpenFile, { hint: 'Ctrl+S' });
    add('Commands', 'Undo', 'undo-2', 'muted', function () { post({ cmd: 'undo' }); }, { hint: 'Ctrl+Z' });
    add('Commands', 'Redo', 'redo-2', 'muted', function () { post({ cmd: 'redo' }); }, { hint: 'Ctrl+Y' });
    add('Commands', 'Apply All Quick Fixes', 'check', 'green', function () { post({ cmd: 'applyQuickFix', fixAll: true }); }, { keywords: 'fix all repair' });
    add('Commands', 'Budget & Engine Pools...', 'sliders', 'gold', function () { modals.openBudgetModal(); }, { keywords: 'limits memory meters' });
    add('Commands', 'Bake Toybox Icon', 'sticker', 'green', function () { post({ cmd: 'bakeIcon', targetName: state.openRelPath }); });
    add('Commands', 'Export Contact Sheet', 'layout-grid', 'green', function () { post({ cmd: 'renderSheet', targetName: state.openRelPath, debugMode: Math.min(5, viewport.getStats().debugMode) }); });
    add('Commands', 'DCC Integrations...', 'external-link', 'blue', function () { modals.openDccModal(); }, { keywords: 'blender trenchbroom' });
    add('Commands', 'Trigger Code Autocomplete', 'sparkles', 'blue', function () {
      setTabViewMode('code');
      switchSubTab('code');
      if (codeIntel) codeIntel.triggerAutocomplete(true);
    }, { hint: 'Ctrl+Space', keywords: 'intellisense complete decl lua schema' });
    add('Commands', 'Go to Definition', 'link', 'blue', function () {
      setTabViewMode('code');
      switchSubTab('code');
      if (codeIntel) codeIntel.triggerGoToDefinition();
    }, { hint: 'F12', keywords: 'jump definition stock override @df:node' });
    add('Commands', 'Go to Symbol in File...', 'braces', 'violet', function () {
      openPalette('@');
    }, { hint: 'Ctrl+Shift+O', keywords: 'symbol outline function hook tag anim decl' });
    add('Commands', 'Go to Line...', 'arrow-down', 'blue', function () {
      openPalette(':');
    }, { hint: 'Ctrl+G', keywords: 'jump line column offset' });
    add('Commands', 'Find in Mod...', 'search', 'blue', function () {
      openModSearchDock();
    }, { hint: 'Ctrl+Shift+F', keywords: 'search replace across mod files' });
    add('Commands', 'Find All References', 'link', 'teal', function () {
      setTabViewMode('code');
      switchSubTab('code');
      if (codeIntel) codeIntel.findAllReferences();
    }, { hint: 'Shift+F12', keywords: 'references usages symbol' });
    add('Commands', 'Rename Symbol...', 'pencil', 'gold', function () {
      setTabViewMode('code');
      switchSubTab('code');
      if (codeIntel) codeIntel.openRenamePopover();
    }, { hint: 'F2', keywords: 'rename refactor symbol identifier' });
    add('Commands', 'Format Document', 'file-code', 'blue', function () {
      setTabViewMode('code');
      switchSubTab('code');
      if (codeIntel) codeIntel.formatDocument();
    }, { hint: 'Shift+Alt+F', keywords: 'indent format prettify decl lua json' });
    add('Views', 'Split Code Editor Right', 'columns-2', 'blue', toggleSecondaryCodePane, { hint: 'Ctrl+\\', keywords: 'split code editor side by side live compiled preview' });
    add('Views', 'Switch Tab to Visual Mode', 'eye', 'violet', function () { setTabViewMode('visual'); }, { hint: 'Alt+1', keywords: 'visual workbench overview' });
    add('Views', 'Switch Tab to Split Mode', 'layout-grid', 'blue', function () { setTabViewMode('split'); }, { hint: 'Alt+2', keywords: 'split 3d viewport code side by side' });
    add('Views', 'Switch Tab to Code Mode', 'file-code', 'blue', function () { setTabViewMode('code'); }, { hint: 'Alt+3', keywords: 'full width code ide' });

    Object.keys(DOMAIN_TITLES).forEach(function (d) {
      var dv = DOMAIN_VISUALS[d];
      add('Views', 'Go to ' + DOMAIN_TITLES[d], dv.icon, dv.tone, function () { switchDomainWorkbench(d); }, { keywords: DOMAIN_TITLES[d] + ' tab' });
    });
    add('Views', 'Open Visual Logic Graph', 'workflow', 'gold', function () {
      if (vscript) vscript.setMode('logic');
      switchSubTab('logic');
    }, { suggested: true, keywords: 'vscript node graph lua branch plug' });
    add('Views', 'Open AI State Machine', 'brain', 'rust', function () {
      if (vscript) vscript.setMode('fsm');
      switchSubTab('logic');
    }, { keywords: 'fsm boss phase enemy behavior' });
    add('Views', 'Open Frame Timeline', 'clock', 'teal', function () {
      switchSubTab('timeline');
    }, { keywords: 'dope sheet keyframe curve animation events' });
    add('Views', 'Open 3D World & Terrain Builder', 'layers', 'module', function () {
      state.pendingStudioView = 'blockout';
      switchDomainWorkbench('world');
    }, { suggested: true, keywords: 'csg brush room volume navmesh blockout doorway 512x256' });
    add('Views', 'Open Terrain Sculpt & Walkability Studio', 'mountain', 'module', function () {
      state.pendingStudioView = 'terrain';
      switchDomainWorkbench('world');
    }, { keywords: 'heightfield terrain sculpt paint slope 46 deg' });
    add('Views', 'Open WYSIWYG HUD & 3D Screen Designer', 'film', 'violet', function () {
      state.pendingStudioView = 'hud';
      switchDomainWorkbench('hud');
    }, { suggested: true, keywords: 'visor reticle widget snap grid bswf terminal ui' });
    add('Views', 'Open Enemy & Projectile Composer', 'skull', 'rust', function () {
      state.pendingStudioView = 'composer';
      switchDomainWorkbench('md6');
    }, { suggested: true, keywords: 'demon kitbash rig projectile trajectory boss' });
    add('Views', 'Open Weapon Spread & Recoil Studio', 'crosshair', 'rust', function () {
      state.pendingStudioView = 'feel';
      switchDomainWorkbench('weapons');
    }, { keywords: 'ballistics pellet recoil ammo cheatkeep gun' });
    add('Views', 'Open Particle & Vector-Field FX Composer', 'sparkles', 'violet', function () {
      state.matFxMode = 'fx';
      state.pendingStudioView = 'composer';
      switchDomainWorkbench('material');
    }, { keywords: 'emitter ribbon fga vortex curl particle effect' });
    add('Views', 'Open Playable Demon & Turret Studio', 'skull', 'rust', function () {
      state.pendingStudioView = 'playable';
      switchDomainWorkbench('md6');
    }, { suggested: true, keywords: 'playable demon vehicle possession turret boom camera' });
    add('Views', 'Open Equipment, Powerups & Loot Studio', 'bomb', 'rust', function () {
      state.pendingStudioView = 'items';
      switchDomainWorkbench('weapons');
    }, { keywords: 'throwable grenade status effect perk rune pinata loot' });
    add('Views', 'Open 3D Terminals & Prefab Kits', 'monitor', 'violet', function () {
      state.pendingStudioView = 'kiosk';
      switchDomainWorkbench('hud');
    }, { keywords: 'touchscreen kiosk zero flash cursor bink2 video prefab kit mystery box' });
    add('Views', 'Open Music, Subtitles & Codex Studio', 'volume-2', 'teal', function () {
      state.pendingStudioView = 'narrative';
      switchDomainWorkbench('audio');
    }, { keywords: 'multi stem combat music dialogue 11 language subtitles datapad codex' });
    add('Views', 'Open Atmosphere & Reverb Studio', 'cloud-fog', 'teal', function () {
      state.matFxMode = 'material';
      state.pendingStudioView = 'atmosphere';
      switchDomainWorkbench('material');
    }, { keywords: 'post process color grade fog degamma skybox weather soundenv reverb' });
    add('Views', 'Open Squadmates & Wave Director', 'swords', 'gold', function () {
      state.pendingStudioView = 'director';
      switchDomainWorkbench('gameplay');
    }, { keywords: 'friendly ai botdef marine squadmate horde roguelike wave director 12 ai' });
    add('Views', 'Open 4-Layer Material & Mask Painter', 'swatch-book', 'violet', function () {
      state.matFxMode = 'material';
      state.pendingStudioView = 'mixer_paint';
      switchDomainWorkbench('material');
    }, { keywords: 'layered pbr height blend recolourable armor mask paint mega2' });
    add('Views', 'Open Glory-Kill & Scene Choreographer', 'clapperboard', 'rust', function () {
      state.pendingStudioView = 'choreo';
      switchDomainWorkbench('md6');
    }, { keywords: 'glory kill chainsaw sync interaction 91 joint pip camera pose preview' });
    add('Views', 'Open Player Skin Weapon Matrix', 'shirt', 'violet', function () {
      state.pendingStudioView = 'skin_matrix';
      switchDomainWorkbench('weapons');
    }, { keywords: 'player skin fp_hands tp_body 91 joint weapon matrix fov clip' });
    add('Views', 'Toggle Explorer', 'panel-left', 'muted', function () { layout.toggleExplorer(); }, { hint: 'Ctrl+B', keywords: 'sidebar files' });
    add('Views', 'Toggle Bottom Dock', 'panel-bottom', 'muted', toggleBottomDock, { hint: 'Ctrl+J', keywords: 'panel problems output' });
    add('Views', 'Toggle 3D Stage', 'box', 'muted', function () { layout.toggleViewport(); });
    add('Views', 'Show Problems', 'triangle-alert', 'rust', function () { setDockTab('problems', true); });
    add('Views', 'Show Build Output', 'terminal', 'muted', function () { setDockTab('output', true); }, { keywords: 'log console' });
    add('Views', 'Toggle Grid', 'grid', 'muted', function () { viewport.toggleOverlay('grid'); });
    add('Views', 'Toggle Bounds', 'box', 'muted', function () { viewport.toggleOverlay('bounds'); });
    add('Views', 'Toggle Wireframe', 'shapes', 'muted', function () { viewport.toggleOverlay('wire'); });
    add('Views', 'Toggle Sockets', 'target', 'muted', function () { viewport.toggleOverlay('sockets'); });
    add('Views', 'Toggle Turntable Orbit', 'orbit', 'muted', function () { viewport.toggleTurntable(); });
    add('Views', 'Reset Layout', 'layout-grid', 'muted', function () { layout.resetAll(); });
    add('Views', 'Switch Theme', 'monitor', 'muted', function () { applyThemeUi(state.theme === 'dark' ? 'light' : 'dark', true); }, { keywords: 'dark light appearance' });

    [0, 6, 7, 8, 2, 1, 5, 3, 4, 9].forEach(function (m) {
      add('Shading', 'Shading: ' + DfIdeViewport.PASS_NAMES[m], 'eye', 'violet', function () { viewport.setDebugMode(m); }, { keywords: 'render pass view mode' });
    });
    ['perspective', 'walk', 'front', 'right', 'top'].forEach(function (v) {
      if (!DfIdeViewport.CAMERA_PRESETS[v]) return;
      add('Camera', 'Camera: ' + DfIdeViewport.CAMERA_PRESETS[v].label, 'focus', 'blue', function () { viewport.setCameraView(v); }, { keywords: 'view angle 83u eye' });
    });
    [['appearance', 'Appearance', 'monitor'], ['paths', 'Game Paths', 'hard-drive'], ['verification', 'Verification', 'shield'], ['rendering', 'Rendering', 'eye']].forEach(function (s) {
      add('Settings', 'Settings: ' + s[1], s[2], 'muted', function () { modals.openSettingsModal(s[0]); });
    });

    var catUnits = (state.unitCatalog && Array.isArray(state.unitCatalog.units)) ? state.unitCatalog.units : [];
    catUnits.forEach(function (u) {
      var uv = unitVisual(u);
      var fCnt = u.fileCount || (Array.isArray(u.members) ? u.members.length : 1);
      var pStem = String(u.primaryFile || '').slice(String(u.primaryFile || '').lastIndexOf('/') + 1).replace(/\.[a-z0-9]+$/i, '');
      items.push({
        group: 'Assets',
        label: u.title || u.root,
        detail: humanUnitKind(u.kind) + ' - ' + fCnt + (fCnt === 1 ? ' file' : ' files') + (pStem ? (' (' + pStem + ')') : ''),
        icon: uv.icon,
        tone: uv.tone,
        keywords: (u.title || '') + ' ' + pStem + ' ' + (u.root || '') + ' ' + (u.primaryFile || ''),
        boost: 65,
        run: (function (unitObj) { return function () { openUnitAssetTab(unitObj); }; })(u)
      });
    });

    state.files.forEach(function (f) {
      var v = ws.fileVisual(f.path, f.category);
      var slash = f.path.lastIndexOf('/');
      var fileBoost = /\.decl$/i.test(f.path) ? 45 : 38;
      items.push({
        group: 'Files', label: f.path.slice(slash + 1), detail: slash > 0 ? f.path.slice(0, slash) : '',
        icon: v.icon, tone: v.tone, keywords: f.path, boost: fileBoost,
        run: (function (rp) { return function () { openProjectFile(rp); }; })(f.path)
      });
    });
    state.stockItems.slice(0, 500).forEach(function (rp) {
      var v = ws.fileVisual(rp, '');
      var slash = rp.lastIndexOf('/');
      items.push({
        group: 'Game Assets', label: rp.slice(slash + 1), detail: slash > 0 ? rp.slice(0, slash) : '',
        icon: v.icon, tone: v.tone, keywords: rp,
        run: function () { post({ cmd: 'stockInspect', resourcePath: rp }); }
      });
    });
    return items;
  }

  /* -------------------------------------------------------------------------
   * Upgraded Command Palette: Ctrl+K, @ Document Symbol Outline (Ctrl+Shift+O),
   * and : Go to Line / Column (Ctrl+G)
   * ------------------------------------------------------------------------- */
  function extractClientDocumentSymbols(relPath, text) {
    var lines = String(text == null ? '' : text).split('\n');
    var p = String(relPath || '').toLowerCase();
    var isLua = /\.lua$/.test(p);
    var isJson = /\.(json|md6rig)$/.test(p);
    var out = [];
    for (var i = 0; i < lines.length && out.length < 300; i++) {
      var ln = lines[i];
      var trimmed = ln.trim();
      if (!trimmed) continue;
      if (isLua) {
        var hookM = trimmed.match(/\b(on\.[a-zA-Z0-9_]+)\s*\(([^)]*)\)/);
        if (hookM) {
          var hArg = hookM[2].replace(/function\s*\([^)]*\).*$/, '').replace(/,\s*$/, '').trim();
          out.push({ name: hookM[1], detail: hArg || 'hook', kind: 'hook', icon: 'zap', tone: 'gold', line: i + 1, col: ln.indexOf(hookM[1]) + 1 });
          continue;
        }
        var fnM = trimmed.match(/^(?:local\s+)?function\s+([a-zA-Z0-9_.:]+)\s*\(([^)]*)\)/);
        if (fnM) {
          out.push({ name: 'function ' + fnM[1], detail: '(' + fnM[2] + ')', kind: 'function', icon: 'braces', tone: 'blue', line: i + 1, col: ln.indexOf('function') + 1 });
          continue;
        }
        var nodeAnnotM = trimmed.match(/--\s*@df:(node|state|section)\s+([A-Za-z0-9_.\-]+)/);
        if (nodeAnnotM) {
          out.push({ name: '@df:' + nodeAnnotM[1] + ' ' + nodeAnnotM[2], detail: 'visual anchor', kind: 'anchor', icon: 'workflow', tone: 'gold', line: i + 1, col: 1 });
        }
      } else if (isJson) {
        var jkM = ln.match(/^\s*"([^"]+)"\s*:\s*(\{|\[|"[^"]*"|-?\d+|true|false)/);
        if (jkM) {
          out.push({ name: jkM[1], detail: jkM[2].charAt(0) === '{' ? 'object' : (jkM[2].charAt(0) === '[' ? 'array' : jkM[2]), kind: 'property', icon: 'key', tone: 'gold', line: i + 1, col: ln.indexOf('"') + 1 });
        }
      } else {
        var typeM = trimmed.match(/^type\s+([a-zA-Z0-9_]+)/);
        if (typeM) {
          out.push({ name: 'type ' + typeM[1], detail: 'archetype', kind: 'archetype', icon: 'skull', tone: 'rust', line: i + 1, col: ln.indexOf('type') + 1 });
          continue;
        }
        var namedSubM = trimmed.match(/^(tag|anim|mod|clip|state|subWeb|layer\d*|stage)\s+"([^"]+)"/);
        if (namedSubM) {
          out.push({ name: namedSubM[1] + ' "' + namedSubM[2] + '"', detail: 'declaration block', kind: 'block', icon: 'circle-play', tone: 'green', line: i + 1, col: ln.indexOf(namedSubM[1]) + 1 });
          continue;
        }
        var blkM = trimmed.match(/^([a-zA-Z_][a-zA-Z0-9_\[\]]*)\s*(?:=\s*)?\{\s*(\/\/.*)?$/);
        if (blkM) {
          out.push({ name: blkM[1], detail: 'block', kind: 'block', icon: 'braces', tone: 'violet', line: i + 1, col: ln.indexOf(blkM[1]) + 1 });
          continue;
        }
        var propM = trimmed.match(/^(name|inherit|class|standin|mesh|model|skeleton|script|damageDecl|projectileDecl|handsModelMD6)\s*(?:=\s*)?("?[^";]+"?)/);
        if (propM) {
          out.push({ name: propM[1], detail: propM[2].trim(), kind: 'field', icon: 'sliders', tone: 'blue', line: i + 1, col: ln.indexOf(propM[1]) + 1 });
        }
      }
    }
    return out;
  }

  function highlightFuzzyHtml(text, idx) {
    if (!idx || !idx.length) return escapeHtml(text);
    var set = Object.create(null);
    for (var i = 0; i < idx.length; i++) set[idx[i]] = true;
    var out = '';
    var open = false;
    for (var c = 0; c < text.length; c++) {
      if (set[c] && !open) { out += '<b>'; open = true; }
      if (!set[c] && open) { out += '</b>'; open = false; }
      out += escapeHtml(text.charAt(c));
    }
    if (open) out += '</b>';
    return out;
  }

  function createEnhancedCommandPalette(o) {
    var overlay = byId('commandPalette');
    var input = byId('cmdkInput');
    var list = byId('cmdkList');
    var closeBtn = byId('btnCloseCmdk');
    var GROUP_ORDER = ['Suggested', 'Assets', 'Files', 'Commands', 'Views', 'Shading', 'Camera', 'Game Assets', 'Settings'];
    var GROUP_LIMIT = { Suggested: 8, Assets: 10, Files: 12, Commands: 12, Views: 8, Shading: 10, Camera: 5, 'Game Assets': 8, Settings: 4 };
    var flat = [];
    var sel = 0;
    var lastFocus = null;
    var requestedSymForOpen = '';

    function activeBufferSnapshot() {
      if (codeIntel) return codeIntel.getCanonicalText();
      var ta = byId('codeTextarea');
      return ta ? ta.value : state.savedContent;
    }

    function ensureSymbolsRequested() {
      if (!state.openRelPath) {
        state.paletteSymbols.symbols = [];
        return;
      }
      var buf = activeBufferSnapshot();
      var sigKey = state.openRelPath + ':' + buf.length;
      if (requestedSymForOpen === sigKey) return;
      requestedSymForOpen = sigKey;
      state.paletteSymbols.relPath = state.openRelPath;
      state.paletteSymbols.symbols = extractClientDocumentSymbols(state.openRelPath, buf);
      var reqId = ++state.reqSeq;
      state.paletteSymbols.activeReqId = reqId;
      post({
        cmd: 'codeIntelSymbols',
        reqId: reqId,
        relPath: state.openRelPath,
        text: buf
      });
    }

    function buildSymbolGroups(rawAfterAt) {
      if (!state.openRelPath) {
        return [];
      }
      ensureSymbolsRequested();
      var sq = String(rawAfterAt || '').trim();
      var syms = state.paletteSymbols.symbols || [];
      var rows = [];
      for (var i = 0; i < syms.length; i++) {
        var s = syms[i];
        var nm = String(s.name || '');
        if (!nm) continue;
        var idx = [];
        var sc = 1000 - i;
        if (sq) {
          var m = ws.fuzzyMatch(sq, nm);
          var md = s.detail ? ws.fuzzyMatch(sq, s.detail) : null;
          if (!m && !md) continue;
          if (m) { sc = m.score; idx = m.idx; }
          else { sc = md.score * 0.6; }
        }
        rows.push({
          score: sc,
          idx: idx,
          it: {
            group: 'Symbols in ' + state.openRelPath,
            label: nm,
            detail: s.detail || s.kind || '',
            icon: s.icon || 'braces',
            tone: s.tone || 'blue',
            hint: 'Ln ' + (s.line || 1),
            run: (function (rel, ln, col) {
              return function () { selectCodeLines(rel, ln, ln, col); };
            })(state.openRelPath, s.line || 1, s.col || 1)
          }
        });
      }
      if (sq) rows.sort(function (a, b) { return b.score - a.score; });
      return rows.length ? [{ group: 'Symbols in ' + state.openRelPath, rows: rows.slice(0, 60) }] : [];
    }

    function buildGotoLineGroups(rawAfterColon) {
      var buf = activeBufferSnapshot();
      var totalLines = Math.max(1, String(buf || '').split('\n').length);
      var fileLbl = state.openRelPath || 'active buffer';
      var trimmed = String(rawAfterColon || '').trim();
      var m = trimmed.match(/^(\d+)(?::(\d+)?)?$/);
      var curLine = codeIntel ? Math.min(totalLines, Math.max(1, (codeIntel.getStats().physicalLineCount ? 1 : 1))) : 1;
      var lineText = byId('cursorLineCol') ? byId('cursorLineCol').textContent : '';
      var curM = String(lineText || '').match(/Ln\s+(\d+)/);
      if (curM) curLine = Math.max(1, Math.min(totalLines, parseInt(curM[1], 10) || 1));

      if (!m) {
        return [{
          group: 'Go to Line (1 - ' + totalLines + ')',
          rows: [{
            score: 1000,
            idx: [],
            it: {
              group: 'Go to Line',
              label: 'Type a line number (1 - ' + totalLines + ') or :line:col to jump in ' + fileLbl,
              detail: 'Currently on line ' + curLine,
              icon: 'arrow-down',
              tone: 'blue',
              hint: 'Enter',
              run: function () {
                if (state.openRelPath) selectCodeLines(state.openRelPath, curLine, curLine, 1);
              }
            }
          }]
        }];
      }

      var targetLine = Math.max(1, Math.min(totalLines, parseInt(m[1], 10) || 1));
      var targetCol = m[2] ? Math.max(1, parseInt(m[2], 10) || 1) : 1;
      var lbl = 'Go to Line ' + targetLine + (m[2] ? (', Column ' + targetCol) : '') + ' in ' + fileLbl;
      return [{
        group: 'Go to Line (1 - ' + totalLines + ')',
        rows: [{
          score: 1000,
          idx: [],
          it: {
            group: 'Go to Line',
            label: lbl,
            detail: totalLines + ' total lines',
            icon: 'arrow-down',
            tone: 'blue',
            hint: 'Enter',
            run: function () {
              if (state.openRelPath) selectCodeLines(state.openRelPath, targetLine, targetLine, targetCol);
              else if (codeIntel) codeIntel.revealRange(targetLine, targetLine, { unfold: true, flash: true, col1Based: targetCol });
            }
          }
        }]
      }];
    }

    function rank(query) {
      var raw = String(query || '');
      if (raw.charAt(0) === '@') {
        return buildSymbolGroups(raw.slice(1));
      }
      if (raw.charAt(0) === ':') {
        return buildGotoLineGroups(raw.slice(1));
      }
      var items = o.getItems() || [];
      var q = raw.trim();
      var buckets = {};
      items.forEach(function (it) {
        if (!q) {
          if (!it.suggested && it.group !== 'Files') return;
          var g0 = it.suggested ? 'Suggested' : it.group;
          (buckets[g0] = buckets[g0] || []).push({ it: it, score: 0, idx: [] });
          return;
        }
        var m = ws.fuzzyMatch(q, it.label);
        var best = m ? { score: m.score, idx: m.idx } : null;
        var md = it.detail ? ws.fuzzyMatch(q, it.detail) : null;
        if (md && (!best || md.score * 0.55 > best.score)) best = { score: md.score * 0.55, idx: [] };
        var mk = it.keywords ? ws.fuzzyMatch(q, it.keywords) : null;
        if (mk && (!best || mk.score * 0.7 > best.score)) best = { score: mk.score * 0.7, idx: [] };
        if (!best) return;
        (buckets[it.group] = buckets[it.group] || []).push({ it: it, score: best.score + (it.boost || 0), idx: best.idx });
      });
      var out = [];
      var groups = GROUP_ORDER.slice();
      if (q) {
        groups.sort(function (a, b) {
          var sa = buckets[a] && buckets[a].length ? Math.max.apply(null, buckets[a].map(function (x) { return x.score; })) : -1e9;
          var sb = buckets[b] && buckets[b].length ? Math.max.apply(null, buckets[b].map(function (x) { return x.score; })) : -1e9;
          return sb - sa;
        });
      }
      groups.forEach(function (g) {
        var arr = buckets[g];
        if (!arr || !arr.length) return;
        if (q) arr.sort(function (a, b) { return b.score - a.score; });
        out.push({ group: g, rows: arr.slice(0, GROUP_LIMIT[g] || 8) });
      });
      return out;
    }

    function render() {
      var groups = rank(input.value);
      flat = [];
      var html = '';
      groups.forEach(function (g) {
        html += '<div class="df-cmdk-group">' + escapeHtml(g.group) + '</div>';
        g.rows.forEach(function (r) {
          var i = flat.length;
          flat.push(r.it);
          html += '<button type="button" class="df-cmdk-item" role="option" data-idx="' + i + '" id="cmdkItem' + i + '">' +
            ws.toneIcon(r.it.icon || 'chevron-right', r.it.tone || 'muted') +
            '<span class="df-cmdk-label">' + highlightFuzzyHtml(r.it.label, r.idx) + '</span>' +
            '<span class="df-cmdk-detail">' + escapeHtml(r.it.detail || '') + '</span>' +
            (r.it.hint ? '<kbd class="df-kbd">' + escapeHtml(r.it.hint) + '</kbd>' : '') +
            '</button>';
        });
      });
      if (!flat.length) {
        var emptyMsg = input.value.charAt(0) === '@'
          ? (state.openRelPath ? 'No matching symbols in ' + state.openRelPath + '.' : 'Open a declaration or script file first to browse its symbols.')
          : 'No matching files, assets, or commands.';
        html = '<div class="df-cmdk-empty">' + escapeHtml(emptyMsg) + '</div>';
      }
      list.innerHTML = html;
      sel = 0;
      syncSel();
    }

    function syncSel() {
      var nodes = list.querySelectorAll('.df-cmdk-item');
      for (var i = 0; i < nodes.length; i++) {
        var on = (i === sel);
        nodes[i].classList.toggle('selected', on);
        nodes[i].setAttribute('aria-selected', on ? 'true' : 'false');
        if (on && nodes[i].scrollIntoView) nodes[i].scrollIntoView({ block: 'nearest' });
      }
      input.setAttribute('aria-activedescendant', flat.length ? ('cmdkItem' + sel) : '');
    }

    function runIndex(i) {
      var it = flat[i];
      if (!it) return false;
      close();
      try { it.run(); } catch (e) {}
      if (o.onRun) o.onRun(it);
      return true;
    }

    function open(query) {
      lastFocus = document.activeElement;
      requestedSymForOpen = '';
      overlay.hidden = false;
      var qStr = query || '';
      input.value = qStr;
      render();
      setTimeout(function () {
        input.focus();
        if (qStr === '@' || qStr === ':') {
          input.setSelectionRange(qStr.length, qStr.length);
        } else {
          input.select();
        }
      }, 0);
    }

    function close() {
      if (overlay.hidden) return;
      overlay.hidden = true;
      if (lastFocus && lastFocus.focus) {
        try { lastFocus.focus(); } catch (e) {}
      }
    }

    state.paletteSymbols.onUpdate = function () {
      if (!overlay.hidden && input.value.charAt(0) === '@') {
        render();
      }
    };

    input.addEventListener('input', render);
    input.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown') { e.preventDefault(); if (flat.length) { sel = (sel + 1) % flat.length; syncSel(); } }
      else if (e.key === 'ArrowUp') { e.preventDefault(); if (flat.length) { sel = (sel - 1 + flat.length) % flat.length; syncSel(); } }
      else if (e.key === 'Enter') { e.preventDefault(); runIndex(sel); }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
      else if (e.key === 'Tab') { e.preventDefault(); }
    });
    list.addEventListener('mousemove', function (e) {
      var b = e.target && e.target.closest ? e.target.closest('.df-cmdk-item') : null;
      if (!b) return;
      var i = parseInt(b.getAttribute('data-idx'), 10);
      if (i !== sel) { sel = i; syncSel(); }
    });
    list.addEventListener('click', function (e) {
      var b = e.target && e.target.closest ? e.target.closest('.df-cmdk-item') : null;
      if (b) runIndex(parseInt(b.getAttribute('data-idx'), 10));
    });
    if (closeBtn) closeBtn.addEventListener('click', close);
    overlay.addEventListener('mousedown', function (e) {
      if (e.target === overlay) close();
    });

    return {
      open: open,
      close: close,
      isOpen: function () { return !overlay.hidden; },
      results: function () { return flat.slice(); },
      selectedIndex: function () { return sel; }
    };
  }

  var palette = createEnhancedCommandPalette({ byId: byId, getItems: paletteItems });

  function openPalette(query) {
    closeMenus();
    if (state.stockItems.length === 0 && state.modDir) {
      post({ cmd: 'stockSearch', query: '', limit: 300 });
    }
    palette.open(query || '');
  }

  function captureNamedScreenshot(fileName) {
    if (!state.hasScreenshotTarget && !state.hasScreenshotDir) {
      return Promise.resolve();
    }
    return waitFrames(90).then(function () {
      var shotP = waitForKind('screenshotCaptured', 8000);
      post({ cmd: 'captureScreenshot', name: fileName });
      return shotP;
    });
  }

  function cssPx(el, prop) {
    return el ? getComputedStyle(el)[prop] : '';
  }

  /* -------------------------------------------------------------------------
   * Automated End-to-End Headless UI Smoke & Multi-Screenshot Verification Suite
   * ------------------------------------------------------------------------- */
  async function runHeadlessSmokeSuite() {
    var receipt = {
      cmd: 'headlessSmokeDone',
      ok: false,
      theme: state.theme,
      modDir: state.modDir,
      openRelPath: '',
      sharedGlobals: {},
      productBoundaries: {},
      domPanes: {},
      computedTokens: {},
      flushLayout: null,
      splitters: null,
      docTabs: null,
      menusChecked: false,
      modalsChecked: false,
      subTabsChecked: false,
      initialAudit: null,
      quickFix: null,
      postFixAudit: null,
      dockTabs: null,
      propertyGrid: null,
      cstEditUndo: null,
      proposalFlow: null,
      palette: null,
      viewportModes: [],
      viewportExtras: null,
      studioPipeSwitch: null,
      screenshotsCaptured: [],
      error: ''
    };
    var dark = (state.theme === 'dark');

    try {
      await waitFrames(40);

      /* Ensure primary entity .decl is open in Split mode so both 3D stage and editor dock are live */
      var targetDecl = '';
      for (var tfi = 0; tfi < state.files.length; tfi++) {
        if (/\.decl$/i.test(state.files[tfi].path)) {
          targetDecl = state.files[tfi].path;
          if (/^entities\//i.test(targetDecl)) break;
        }
      }
      if (targetDecl && state.openRelPath !== targetDecl) {
        var bootLoadP = waitForKind('fileLoaded', 5000);
        post({ cmd: 'readFile', relPath: targetDecl });
        await bootLoadP;
      }
      if (getActiveTab()) {
        setTabViewMode('split');
        switchSubTab('code');
      }
      await waitFrames(20);

      /* 1. Shared snapmap-plus JS globals & strict product-boundary removals */
      receipt.sharedGlobals = {
        declSchema: typeof DECL_SCHEMA === 'object' && !!DECL_SCHEMA,
        snapmapDecl: typeof SnapmapDecl === 'object' && !!SnapmapDecl,
        typedInspector: typeof SnapmapTypedInspector === 'object' && !!SnapmapTypedInspector,
        pageKeys: typeof pageKeys === 'object' && !!pageKeys
      };
      for (var gk in receipt.sharedGlobals) {
        if (!receipt.sharedGlobals[gk]) {
          throw new Error('Missing shared Studio JS module: ' + gk);
        }
      }

      receipt.productBoundaries = {
        noPublishBtn: !byId('btnPublish'),
        noPublishModal: !byId('publishModal'),
        noPubKeyModal: !byId('pubKeyModal'),
        noPublishingKeyGlobal: typeof publishingKey === 'undefined',
        noTimelineCanvasMount: !byId('fxTimelineMount'),
        noTimelineCanvasGlobal: typeof timelineCanvas === 'undefined',
        noTabstripBudgetCramBar: !byId('budgetStrip'),
        noMenubarSaltPill: !byId('modSaltPill'),
        noMenubarTxPill: !byId('undoCountPill'),
        noMenubarLivelinkPill: !byId('livelinkPill'),
        noReloadInDoomBtn: !byId('btnReloadLive') && !byId('menuToolsReload'),
        noLivelinkStatus: !byId('livelinkStatusText'),
        hasSaveModAsModal: !!byId('saveModAsModal'),
        hasAddToModModal: !!byId('addToModModal'),
        noExplorerMountsTab: !byId('tabLeftStock') && !byId('stockBrowserPane'),
        noLegacyDomainTabstrip: !byId('domainTabstrip'),
        noBottomDockCoopSim: !byId('dockTabSim') && !byId('coopSimPane') && typeof window.DfCoopSim === 'undefined',
        noEditorCategoryPill: !byId('editorCategoryPill'),
        noFloatingViewportPill: !document.querySelector('.df-viewport-caption')
      };
      for (var bk in receipt.productBoundaries) {
        if (!receipt.productBoundaries[bk]) {
          throw new Error('Product boundary / clutter removal failed: ' + bk);
        }
      }

      /* 2. Required DOM panes exist with non-zero layout bounds */
      var requiredIds = [
        'topCommandBar', 'appMenus', 'btnCommandPalette', 'docTabstripBar', 'docTabstrip', 'leftSidebar',
        'viewportPanel', 'viewportToolbar', 'viewportCanvas', 'viewportPassSelect', 'viewportCameraSelect',
        'viewportFooter', 'editorPanel', 'editorBreadcrumb', 'editorSubtabsBar', 'codeEditorWrap',
        'problemsDrawer', 'ideStatusbar'
      ];
      for (var i = 0; i < requiredIds.length; i++) {
        var el = byId(requiredIds[i]);
        var rc = el ? el.getBoundingClientRect() : null;
        var valid = !!(el && rc && rc.width > 20 && rc.height >= 20);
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

      var kindBadges = document.querySelectorAll('#projectTree .pf-kind');
      if (kindBadges.length !== 0) {
        throw new Error('Expected 0 redundant .pf-kind badges in Explorer, got ' + kindBadges.length);
      }
      var tonedIcons = document.querySelectorAll('#projectTree .df-ticon[class*="tone-"]').length;
      if (tonedIcons < 3) {
        throw new Error('Expected semantic tone icons in Explorer, got ' + tonedIcons);
      }
      var openFoldersOnBoot = document.querySelectorAll('#projectTree .pf-folder.pf-open').length;
      if (openFoldersOnBoot !== 0) {
        throw new Error('Expected all Explorer folders collapsed on open, got ' + openFoldersOnBoot + ' open');
      }
      var fnames = document.querySelectorAll('#projectTree .pf-fname');
      for (var fni = 0; fni < fnames.length; fni++) {
        if (fnames[fni].textContent === 'Mod Root') {
          throw new Error('Unexpected synthetic Mod Root folder in Explorer');
        }
      }
      var hasModJson = state.files.some(function (f) { return f.path === 'mod.json'; });
      if (hasModJson && !document.querySelector('#projectTree > .pf-item[data-rel-path="mod.json"]')) {
        throw new Error('Expected mod.json directly at root level of #projectTree');
      }

      /* 2b. Unified Frameless Top Bar + Snapmap+-Styled .win-controls + 8 .rz Resize Strips */
      var winChrome = verifyWindowChromeDom();
      var maxOnP = waitForKind('windowState', 3000);
      byId('winMax').click();
      var maxOnMsg = await maxOnP;
      var rzHidden = getComputedStyle(document.querySelector('#ideRoot > .rz')).display === 'none';
      var maxIcon = byId('winMaxUse').getAttribute('href');
      var maxOffP = waitForKind('windowState', 3000);
      byId('winMax').click();
      var maxOffMsg = await maxOffP;
      var restoreIcon = byId('winMaxUse').getAttribute('href');
      if (!maxOnMsg.maximized || maxOffMsg.maximized || !rzHidden || maxIcon !== '#icon-copy' || restoreIcon !== '#icon-square') {
        throw new Error('Snapmap+ .win-controls maximize/restore state check failed');
      }
      winChrome.maximizeToggleOk = true;
      receipt.windowChrome = winChrome;

      /* 3. Flush docked layout: structural panes have 0px radius and no outer gutters */
      var flushIds = ['docTabstripBar', 'leftSidebar', 'viewportPanel', 'editorPanel', 'problemsDrawer', 'paneLogic', 'paneTimeline'];
      receipt.flushLayout = {
        radii: {},
        mainPadding: cssPx(byId('mainWorkspace'), 'paddingTop'),
        mainGap: cssPx(byId('mainWorkspace'), 'columnGap'),
        codePanePadding: cssPx(byId('paneCode'), 'paddingTop'),
        codeEditorRadius: cssPx(byId('codeEditorWrap'), 'borderTopLeftRadius'),
        toolbarRadius: cssPx(byId('viewportToolbar'), 'borderTopLeftRadius')
      };
      var allFlush = true;
      flushIds.forEach(function (id) {
        var r = cssPx(byId(id), 'borderTopLeftRadius');
        receipt.flushLayout.radii[id] = r;
        if (r !== '0px') allFlush = false;
      });
      allFlush = allFlush && receipt.flushLayout.mainPadding === '0px' && receipt.flushLayout.codePanePadding === '0px' &&
                 receipt.flushLayout.codeEditorRadius === '0px' && receipt.flushLayout.toolbarRadius === '0px';
      receipt.flushLayout.flushRadiiOk = allFlush;
      if (!allFlush) {
        throw new Error('Structural panes must be flush with 0px radius: ' + JSON.stringify(receipt.flushLayout));
      }

      /* 4. Draggable splitters, double-click reset, Ctrl+B explorer and Ctrl+J dock toggles */
      var sb = byId('leftSidebar');
      var spl = byId('splitLeft');
      var w0 = sb.getBoundingClientRect().width;
      var sr = spl.getBoundingClientRect();
      var sx = sr.left + sr.width / 2;
      var sy = sr.top + 60;
      var pev = function (type, x) {
        spl.dispatchEvent(new PointerEvent(type, {
          bubbles: true, cancelable: true, clientX: x, clientY: sy, button: 0,
          buttons: type === 'pointerup' ? 0 : 1, pointerId: 1, pointerType: 'mouse', isPrimary: true
        }));
      };
      pev('pointerdown', sx);
      pev('pointermove', sx + 30);
      pev('pointermove', sx + 60);
      pev('pointerup', sx + 60);
      await waitFrames(30);
      var w1 = sb.getBoundingClientRect().width;
      spl.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true }));
      await waitFrames(30);
      var w2 = sb.getBoundingClientRect().width;
      handleShortcutName('Ctrl+B');
      await waitFrames(10);
      var explorerHidden = sb.hidden && sb.getBoundingClientRect().width === 0;
      handleShortcutName('Ctrl+B');
      await waitFrames(10);
      var explorerShown = !sb.hidden && sb.getBoundingClientRect().width > 120;
      handleShortcutName('Ctrl+J');
      await waitFrames(10);
      var dockOpened = !byId('problemsDrawer').classList.contains('collapsed') && !byId('splitBottom').hidden;
      handleShortcutName('Ctrl+J');
      await waitFrames(10);
      var dockClosed = byId('problemsDrawer').classList.contains('collapsed') && byId('splitBottom').hidden;
      receipt.splitters = {
        before: Math.round(w0),
        dragged: Math.round(w1),
        reset: Math.round(w2),
        splitterDragOk: Math.abs((w1 - w0) - 60) <= 4,
        splitterResetOk: Math.abs(w2 - layout.defaults.left) <= 2,
        explorerToggleOk: explorerHidden && explorerShown,
        bottomToggleOk: dockOpened && dockClosed
      };
      if (!receipt.splitters.splitterDragOk || !receipt.splitters.splitterResetOk ||
          !receipt.splitters.explorerToggleOk || !receipt.splitters.bottomToggleOk) {
        throw new Error('Splitter / pane toggle check failed: ' + JSON.stringify(receipt.splitters));
      }

      /* 5. studio.css computed tokens & no Verify/primary buttons in menubar or bottom dock bar */
      var rootCs = getComputedStyle(document.documentElement);
      var primaryBtnCs = getComputedStyle(byId('btnConfirmNewMod'));
      var menubarPrimaries = document.querySelectorAll('#topCommandBar .btn.primary');
      var dockPrimaries = document.querySelectorAll('#problemsBarHead .btn.primary');
      var dockTabBtns = document.querySelectorAll('#problemsBarHead [data-dock-tab]');
      if (menubarPrimaries.length !== 0 || dockPrimaries.length !== 0 || byId('btnVerify') || dockTabBtns.length !== 3) {
        throw new Error('Expected 0 .btn.primary in menubar/dock and exact 3 bottom dock tabs (Problems | Build Output | Search), got ' +
                        menubarPrimaries.length + ' / ' + dockPrimaries.length + ' / tabs=' + dockTabBtns.length);
      }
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
        primaryBtnColor: primaryBtnCs.color,
        primaryBtnBorder: primaryBtnCs.borderTopColor
      };
      if (dark && receipt.computedTokens.bg.toLowerCase() !== '#191a1d') {
        throw new Error('Dark theme --bg mismatch: got ' + receipt.computedTokens.bg);
      }
      if (!dark && receipt.computedTokens.bg.toLowerCase() !== '#eef0f3') {
        throw new Error('Light theme --bg mismatch: got ' + receipt.computedTokens.bg);
      }

      /* 6. AI Proposal Review before clean screenshots */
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

      /* 7. Open primary entity .decl in Split mode (3D Stage + Code) and run Verify */
      if (targetDecl && state.openRelPath !== targetDecl) {
        var openDeclP = waitForKind('fileLoaded', 5000);
        post({ cmd: 'readFile', relPath: targetDecl });
        await openDeclP;
      }
      setTabViewMode('split');
      switchSubTab('code');
      await viewport.setDebugMode(0);

      var verifyP = waitForKind('verifyResult', 12000);
      byId('menuToolsVerify').click();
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

      if (dark && state.hasScreenshotDir) {
        setLeftTab('project');
        await captureNamedScreenshot('doomforge_clean_files_dark.png');
        receipt.screenshotsCaptured.push('doomforge_clean_files_dark.png');
        setLeftTab('assets');
      } else if (state.hasScreenshotTarget && !state.hasScreenshotDir) {
        await captureNamedScreenshot('');
      }

      /* 7b. Multi-Tab Independence, Per-Tab Visual | Split | Code, mod.json Overview, & Peek Compiled */
      var modOverviewOk = true;
      if (hasModJson) {
        var mjLoadP = waitForKind('fileLoaded', 5000);
        openProjectFile('mod.json');
        await mjLoadP;
        await waitFrames(15);
        modOverviewOk = (state.openRelPath === 'mod.json' && !byId('modOverviewPane').hidden && byId('editorPanel').hidden && state.openTabs.length >= 2);
        if (dark && state.hasScreenshotDir) {
          await captureNamedScreenshot('doomforge_mod_overview_dark.png');
          receipt.screenshotsCaptured.push('doomforge_mod_overview_dark.png');
        }
        setTabViewMode('code');
        await waitFrames(10);
        if (state.openRelPath !== 'mod.json' || !byId('visualStageHost').hidden || byId('editorPanel').hidden) {
          throw new Error('Switching mod.json Overview -> Code failed or switched file');
        }
      }
      if (targetDecl) {
        activateTab('file:' + targetDecl.toLowerCase());
        await waitFrames(10);
        setTabViewMode('code');
        await waitFrames(10);
        var stageW = byId('stageSplitHost').getBoundingClientRect().width;
        var edW = byId('editorPanel').getBoundingClientRect().width;
        var fullWidthCodeOk = (state.openRelPath === targetDecl && byId('visualStageHost').hidden && Math.abs(edW - stageW) <= 6);
        if (!fullWidthCodeOk) {
          throw new Error('Code mode must expand #editorPanel to full center width on the same tab: edW=' + edW + ' stageW=' + stageW);
        }
        if (dark && state.hasScreenshotDir) {
          await captureNamedScreenshot('doomforge_code_ide_dark.png');
          receipt.screenshotsCaptured.push('doomforge_code_ide_dark.png');
        }
        var peekP = waitForKind('codeIntelCompilePreviewResult', 5000);
        byId('btnPeekCompiled').click();
        var peekMsg = await peekP;
        await waitFrames(10);
        var compiledTabOk = !!(peekMsg && peekMsg.ok && getActiveTab() && getActiveTab().kind === 'compiled' &&
                               peekMsg.compiledText && peekMsg.compiledText.indexOf('inherit') !== -1);
        if (!compiledTabOk) {
          throw new Error('Peek Compiled Engine Decl failed: ' + JSON.stringify(peekMsg));
        }
        closeTab(getActiveTab().id);
        activateTab('file:' + targetDecl.toLowerCase());
        setTabViewMode('split');
        await waitFrames(10);
        receipt.docTabs = {
          modOverviewOk: modOverviewOk,
          fullWidthCodeOk: fullWidthCodeOk,
          compiledPreviewOk: compiledTabOk,
          docTabsOk: modOverviewOk && fullWidthCodeOk && compiledTabOk
        };
      }

      /* 8. Quick-Fix in Problems -> 0 issues -> dock collapses to the 26px bar */
      var fixBtns = document.querySelectorAll('#problemsList .btn-quick-fix');
      if (fixBtns.length > 0) {
        var fixDoneP = waitForKind('quickFixResult', 10000);
        if (fixBtns.length === 1) fixBtns[0].click();
        else byId('btnFixAll').click();
        var qf = await fixDoneP;
        receipt.quickFix = {
          clicked: true,
          fixesApplied: qf.fixesApplied,
          passedAfter: qf.passedAfter,
          warmMs: qf.warmMs,
          collapsedAfterClean: byId('problemsDrawer').classList.contains('collapsed')
        };
        receipt.postFixAudit = {
          passed: !!(state.lastVerify && state.lastVerify.passed),
          errorCount: state.lastVerify ? state.lastVerify.errorCount : -1,
          warmMs: state.lastVerify ? state.lastVerify.warmMs : 0
        };
        if (!receipt.postFixAudit.passed || receipt.postFixAudit.errorCount !== 0) {
          throw new Error('Expected 0 errors after Quick-Fix, got ' + receipt.postFixAudit.errorCount);
        }
      } else {
        receipt.quickFix = { clicked: false, fixesApplied: 0, passedAfter: v1.passed, warmMs: v1.warmMs };
        receipt.postFixAudit = receipt.initialAudit;
      }

      /* 8b. Unit-Slice Assets Explorer (Assets | Files), Composite Multi-File Asset Tab, & Slice Closure */
      setLeftTab('assets');
      var catRefreshP = waitForKind('unitCatalogResult', 6000);
      requestUnitCatalogRefresh(true);
      await catRefreshP;
      await waitFrames(15);

      var assetsPaneVis = !byId('assetsTreePane').hidden && byId('projectTreePane').hidden;
      var catUnitsNow = (state.unitCatalog && Array.isArray(state.unitCatalog.units)) ? state.unitCatalog.units : [];
      var assetRowsCount = document.querySelectorAll('#assetsTree .df-unit-row').length;
      if (!assetsPaneVis || catUnitsNow.length < 1 || assetRowsCount < 1) {
        throw new Error('Assets explorer failed to render modunit slices: vis=' + assetsPaneVis + ' units=' + catUnitsNow.length + ' rows=' + assetRowsCount);
      }

      var primaryUnit = (targetDecl ? findUnitByPrimaryFile(targetDecl) : null) || catUnitsNow[0];
      openUnitAssetTab(primaryUnit);
      await waitUntil(function () {
        var at = getActiveTab();
        return !!(at && at.kind === 'unit' && at.relPath);
      }, 4000);
      setTabViewMode('split');
      switchSubTab('code');
      await waitFrames(15);

      var uTabNow = getActiveTab();
      var memberBarEl = byId('unitMemberBar');
      var memberBarFlush = cssPx(memberBarEl, 'borderTopLeftRadius') === '0px';
      var pillBtns = document.querySelectorAll('#unitMemberPills .df-unit-pill');
      var memberSwitchSameTabOk = true;

      if (dark && state.hasScreenshotDir) {
        await captureNamedScreenshot('doomforge_unit_assets_dark.png');
        receipt.screenshotsCaptured.push('doomforge_unit_assets_dark.png');
      }

      if (pillBtns.length >= 2) {
        var tabCountBeforeSwitch = state.openTabs.length;
        var tabIdBeforeSwitch = uTabNow.id;
        var secondPath = pillBtns[1].getAttribute('data-unit-member');
        var needLoad2 = !(uTabNow.memberBuffers && uTabNow.memberBuffers[secondPath.toLowerCase()]);
        var load2P = needLoad2 ? waitForKind('fileLoaded', 4000) : Promise.resolve(null);
        pillBtns[1].click();
        await load2P;
        await waitFrames(12);
        var afterSecondOk = (getActiveTab() && getActiveTab().id === tabIdBeforeSwitch &&
                             state.openTabs.length === tabCountBeforeSwitch &&
                             state.openRelPath.toLowerCase() === secondPath.toLowerCase() &&
                             !byId('visualStageHost').hidden);
        var firstPillNow = document.querySelector('#unitMemberPills .df-unit-pill');
        if (firstPillNow) firstPillNow.click();
        await waitFrames(10);
        var backToFirstOk = (state.openRelPath.toLowerCase() === (primaryUnit.primaryFile || '').toLowerCase());
        memberSwitchSameTabOk = afterSecondOk && backToFirstOk;
      }

      byId('btnToggleUnitClosure').click();
      await waitUntil(function () {
        var at = getActiveTab();
        return !!(at && at.hash && at.hash.length === 64);
      }, 4000);
      await waitFrames(15);
      var paneClosureEl = byId('paneClosure');
      var closureFlushOk = !paneClosureEl.hidden && cssPx(paneClosureEl, 'borderTopLeftRadius') === '0px';
      var hashVal = (getActiveTab() && getActiveTab().hash) ? getActiveTab().hash : '';
      var hashHex64Ok = /^[0-9a-f]{64}$/.test(hashVal);
      var closureRowsCount = document.querySelectorAll('#unitClosureMount .df-closure-row').length;

      if (!dark && state.hasScreenshotDir) {
        await captureNamedScreenshot('doomforge_unit_closure_light.png');
        receipt.screenshotsCaptured.push('doomforge_unit_closure_light.png');
      }

      switchSubTab('code');
      await waitFrames(8);

      var editableMembersCount = (uTabNow && Array.isArray(uTabNow.members))
        ? uTabNow.members.filter(function (m) { return !!m.editable; }).length
        : 0;
      receipt.unitAssets = {
        assetsExplorerVisible: assetsPaneVis,
        unitCount: catUnitsNow.length,
        activeUnitRoot: uTabNow ? uTabNow.unitRoot : '',
        memberCount: uTabNow && Array.isArray(uTabNow.members) ? uTabNow.members.length : 0,
        editableMembersCount: editableMembersCount,
        pillCount: pillBtns.length,
        memberBarFlush: memberBarFlush,
        memberSwitchSameTabOk: memberSwitchSameTabOk,
        closureFlushOk: closureFlushOk,
        hashHex64Ok: hashHex64Ok,
        closureRowsCount: closureRowsCount,
        unitAssetsOk: assetsPaneVis && catUnitsNow.length >= 1 && !!uTabNow && uTabNow.kind === 'unit' &&
                      !memberBarEl.hidden && memberBarFlush && memberSwitchSameTabOk &&
                      closureFlushOk && hashHex64Ok && closureRowsCount >= 1 &&
                      (editableMembersCount < 2 || pillBtns.length >= 2)
      };
      if (!receipt.unitAssets.unitAssetsOk) {
        throw new Error('Unit-Slice Assets verification failed: ' + JSON.stringify(receipt.unitAssets));
      }
      /* 9. Bottom dock (Problems + Build Output) & Play Sandbox Center Tab (F5) */
      byId('dockTabOutput').click();
      await waitFrames(10);
      var outVisible = !byId('buildOutputLog').hidden && !byId('problemsDrawer').classList.contains('collapsed');
      var outLines = byId('buildOutputLog').children.length;
      byId('dockTabProblems').click();
      setProblemsExpanded(false);

      openSandboxTab(false);
      await waitFrames(10);
      var simVisible = !byId('sandboxStagePane').hidden && !!byId('btnRunOfflineSim');
      var simP = waitForKind('simResult', 5000);
      byId('btnRunOfflineSim').click();
      var simRes = await simP;
      await waitFrames(10);
      if (dark && state.hasScreenshotDir) {
        await captureNamedScreenshot('doomforge_sandbox_dark.png');
        receipt.screenshotsCaptured.push('doomforge_sandbox_dark.png');
      }
      closeTab('sandbox:__play__');
      if (targetDecl) activateTab('file:' + targetDecl.toLowerCase());

      receipt.dockTabs = { outVisible: outVisible, outLines: outLines, simVisible: simVisible, simRan: !!simRes, dockTabsOk: outVisible && outLines >= 2 && simVisible && !!simRes };
      if (!receipt.dockTabs.dockTabsOk) {
        throw new Error('Bottom dock & Play Sandbox check failed: ' + JSON.stringify(receipt.dockTabs));
      }

      /* 10. Two-column property grid + CST comment-preserving edit + File -> Undo */
      if (targetDecl) {
        activateTab('file:' + targetDecl.toLowerCase());
        setTabViewMode('split');
        var originalText = byId('codeTextarea').value;
        var hadComment = originalText.indexOf('//') !== -1;

        byId('subTabProps').click();
        if (byId('paneProps').hidden) {
          throw new Error('Properties sub-tab failed to activate');
        }
        await waitFrames(20);
        var pgRows = document.querySelectorAll('#cstInspectorHost .df-pg-row');
        var nameRow = document.querySelector('#cstInspectorHost .df-pg-row[data-key="name"]');
        var enumSel = document.querySelector('#cstInspectorHost .df-pg-row[data-kind="enum"] select');
        var boolTog = document.querySelector('#cstInspectorHost .df-pg-row[data-kind="bool"] .ti-toggle');
        var catHeads = document.querySelectorAll('#cstInspectorHost .df-pg-cat-head').length;
        var labelEl = nameRow ? nameRow.querySelector('.df-pg-label') : null;
        var ratio = (labelEl && nameRow) ? labelEl.getBoundingClientRect().width / nameRow.getBoundingClientRect().width : 0;
        var pfi = byId('propFilterInput');
        pfi.value = 'stand';
        pfi.dispatchEvent(new Event('input', { bubbles: true }));
        var filteredRows = document.querySelectorAll('#cstInspectorHost .df-pg-row').length;
        pfi.value = '';
        pfi.dispatchEvent(new Event('input', { bubbles: true }));

        if (dark && state.hasScreenshotDir) {
          await captureNamedScreenshot('doomforge_clean_properties_dark.png');
          receipt.screenshotsCaptured.push('doomforge_clean_properties_dark.png');
        }

        if (!nameRow) throw new Error('Property grid has no name row');
        var nameInput = nameRow.querySelector('input[type=text]');
        var patchLoadP = waitForKind('fileLoaded', 5000);
        nameInput.value = 'Doomforge Verified Asset';
        nameInput.dispatchEvent(new Event('change', { bubbles: true }));
        var patchedMsg = await patchLoadP;
        var patchedText = patchedMsg.content || '';
        var commentKept = !hadComment || (patchedText.indexOf('//') !== -1);
        var valApplied = patchedText.indexOf('Doomforge Verified Asset') !== -1;
        await waitFrames(10);
        byId('subTabProps').click();
        await waitFrames(10);
        var resetVisible = !!document.querySelector('#cstInspectorHost .df-pg-row.modified[data-key="name"] .df-pg-reset');

        byId('menuBtnFile').click();
        if (byId('menu-file').hidden) throw new Error('File menu popup did not open');
        var undoResP = waitForKind('undoRedoResult', 5000);
        var undoLoadP = waitForKind('fileLoaded', 5000);
        byId('menuFileUndo').click();
        await undoResP;
        var undoneMsg = await undoLoadP;
        var restoredExact = (undoneMsg.content === originalText);
        await waitFrames(10);
        byId('subTabProps').click();
        await waitFrames(10);
        var modifiedAfterUndo = document.querySelectorAll('#cstInspectorHost .df-pg-row.modified').length;

        byId('subTabCode').click();

        receipt.propertyGrid = {
          rows: pgRows.length,
          categories: catHeads,
          hasEnumSelect: !!enumSel,
          hasBoolToggle: !!boolTog,
          labelRatio: Math.round(ratio * 100) / 100,
          filterRows: filteredRows,
          resetVisible: resetVisible,
          modifiedAfterUndo: modifiedAfterUndo
        };
        receipt.propertyGrid.propGridOk = pgRows.length >= 3 && catHeads >= 2 && !!enumSel && !!boolTog &&
          ratio > 0.33 && ratio < 0.43 && filteredRows === 1 && resetVisible && modifiedAfterUndo === 0;
        receipt.cstEditUndo = {
          file: targetDecl,
          valApplied: valApplied,
          commentsPreserved: commentKept,
          undoRestoredExact: restoredExact
        };
        if (!receipt.propertyGrid.propGridOk) {
          throw new Error('Property grid check failed: ' + JSON.stringify(receipt.propertyGrid));
        }
        if (!valApplied || !commentKept || !restoredExact) {
          throw new Error('CST edit + Undo round-trip failed on ' + targetDecl);
        }
      }

      /* 11. Per-file Visual mode + Add to Mod real World Room (.map) + unobstructed 3D viewport */
      if (dark) {
        await openStudioTabForDomain('md6');
        if (state.activeSubTab !== 'visual' || byId('paneVisual').hidden) {
          throw new Error('Actor visual mode did not activate Visual sub-tab');
        }
        await waitFrames(120);
        var vpRect = byId('viewportPanel').getBoundingClientRect();
        var stgRect = byId('viewportStageWrap').getBoundingClientRect();
        if (stgRect.height < vpRect.height - 60) {
          throw new Error('3D viewport stage is obstructed (stage ' + stgRect.height + ' vs panel ' + vpRect.height + ')');
        }
        if (state.hasScreenshotDir) {
          await captureNamedScreenshot('doomforge_clean_actors_dark.png');
          receipt.screenshotsCaptured.push('doomforge_clean_actors_dark.png');
        }

        await openStudioTabForDomain('material');
        if (byId('matFxModeBar').hidden) {
          throw new Error('Materials & FX inline mode bar did not appear');
        }
        byId('btnMatFxParticles').click();
        await waitFrames(40);
        byId('btnMatFxMaterial').click();
      }

      /* Test Add to Mod modal creating a real Valve-220 room (.studio/sources/rooms/test_chamber.map) */
      for (var sti0 = state.openTabs.length - 1; sti0 >= 0; sti0--) {
        if (state.openTabs[sti0].id.indexOf('studio:') === 0) closeTab(state.openTabs[sti0].id);
      }
      if (targetDecl) {
        activateTab('file:' + targetDecl.toLowerCase());
        setTabViewMode('split');
        switchSubTab('code');
      }
      byId('menuBtnFile').click();
      byId('menuFileAddToMod').click();
      await waitFrames(20);
      if (dark && state.hasScreenshotDir) {
        await captureNamedScreenshot('doomforge_add_to_mod_dark.png');
        receipt.screenshotsCaptured.push('doomforge_add_to_mod_dark.png');
      }
      var atmSel = byId('atmKindSelect');
      var atmTitle = byId('atmTitleInput');
      atmSel.value = 'world';
      atmSel.dispatchEvent(new Event('change', { bubbles: true }));
      atmTitle.value = 'Test Chamber';
      atmTitle.dispatchEvent(new Event('input', { bubbles: true }));
      var roomCreatedP = waitForKind('fileLoaded', 5000);
      byId('btnConfirmAddToMod').click();
      await roomCreatedP;
      await waitFrames(120);
      var worldsVpSt = await viewport.requestFrame();
      if (!worldsVpSt.worldActive || worldsVpSt.tris <= 0 || !worldsVpSt.nonBlank) {
        throw new Error('Room tab created by Add to Mod must render active 3D world geometry (tris > 0), got: ' + JSON.stringify(worldsVpSt));
      }
      receipt.worldsViewportOk = true;
      receipt.worldsViewportTris = worldsVpSt.tris;
      if (!dark && state.hasScreenshotDir) {
        await viewport.setOverlay('bounds', true);
        await captureNamedScreenshot('doomforge_clean_worlds_light.png');
        receipt.screenshotsCaptured.push('doomforge_clean_worlds_light.png');
        await viewport.setOverlay('bounds', false);
      }
      receipt.subTabsChecked = true;

      /* 11b. Phase 6 Visual Logic, AI State Machine & Frame Timeline sub-tabs */
      if (targetDecl) {
        activateTab('file:' + targetDecl.toLowerCase());
        setTabViewMode('split');
      }
      var subTabLogicEl = byId('subTabLogic');
      var subTabTimelineEl = byId('subTabTimeline');
      if (!subTabLogicEl || !subTabTimelineEl) {
        throw new Error('Missing #subTabLogic or #subTabTimeline in #editorSubtabsBar');
      }
      subTabLogicEl.click();
      await waitUntil(function () {
        var st = vscript ? vscript.getStats() : null;
        return !!(st && st.renderedItems >= 3);
      }, 5000);
      var paneLogicEl = byId('paneLogic');
      var paneLogicR = cssPx(paneLogicEl, 'borderTopLeftRadius');
      var logicSt = vscript ? vscript.getStats() : null;
      if (!paneLogicEl || paneLogicEl.hidden || paneLogicR !== '0px' || !logicSt || logicSt.renderedItems < 3) {
        throw new Error('Logic Graph sub-tab verification failed: ' + JSON.stringify({ radius: paneLogicR, stats: logicSt }));
      }
      if (state.hasScreenshotDir) {
        await captureNamedScreenshot(dark ? 'doomforge_phase6_logic_dark.png' : 'doomforge_phase6_logic_light.png');
      }
      byId('vsModeFsm').click();
      await waitUntil(function () {
        var st = vscript ? vscript.getStats() : null;
        return !!(st && st.mode === 'fsm' && st.states >= 3);
      }, 5000);
      var fsmSt = vscript ? vscript.getStats() : null;
      if (!fsmSt || fsmSt.mode !== 'fsm' || fsmSt.states < 3) {
        throw new Error('State Machine mode verification failed: ' + JSON.stringify(fsmSt));
      }
      if (dark && state.hasScreenshotDir) {
        await captureNamedScreenshot('doomforge_phase6_fsm_dark.png');
      }
      byId('vsModeLogic').click();

      subTabTimelineEl.click();
      await waitFrames(18);
      var paneTlEl = byId('paneTimeline');
      var paneTlR = cssPx(paneTlEl, 'borderTopLeftRadius');
      var emptyTlSt = timeline ? timeline.getStats() : null;
      if (!paneTlEl || paneTlEl.hidden || paneTlR !== '0px' || !emptyTlSt || emptyTlSt.tracks !== 0) {
        throw new Error('Timeline empty-state verification failed: ' + JSON.stringify({ radius: paneTlR, stats: emptyTlSt }));
      }
      var dftSel = byId('dftDocSelect');
      if (dftSel) {
        dftSel.value = 'tpl:actor-attack';
        dftSel.dispatchEvent(new Event('change', { bubbles: true }));
      }
      await waitUntil(function () {
        var st = timeline ? timeline.getStats() : null;
        return !!(st && st.tracks === 5);
      }, 5000);
      var tlSt = timeline ? timeline.getStats() : null;
      if (!tlSt || tlSt.tracks !== 5 || tlSt.safeMaxFrame !== tlSt.numFrames - 2) {
        throw new Error('Timeline template verification failed: ' + JSON.stringify({ radius: paneTlR, stats: tlSt }));
      }
      if (state.hasScreenshotDir) {
        await captureNamedScreenshot(dark ? 'doomforge_phase6_timeline_dark.png' : 'doomforge_phase6_timeline_light.png');
      }

      var pItems = paletteItems();
      var hasPalLogic = pItems.some(function (x) { return x.label === 'Open Visual Logic Graph'; });
      var hasPalFsm = pItems.some(function (x) { return x.label === 'Open AI State Machine'; });
      var hasPalTl = pItems.some(function (x) { return x.label === 'Open Frame Timeline'; });
      if (!hasPalLogic || !hasPalFsm || !hasPalTl) {
        throw new Error('Missing Phase 6 Visual Logic / FSM / Timeline entries in Command Palette');
      }
      receipt.phase6LogicTimeline = {
        paneLogicRadius: paneLogicR,
        paneTimelineRadius: paneTlR,
        logicNodes: logicSt.renderedItems,
        logicWires: logicSt.renderedWires,
        catalogNodes: logicSt.catalogNodes,
        fsmStates: fsmSt.states,
        fsmTransitions: fsmSt.transitions,
        timelineTracks: tlSt.tracks,
        timelineSafeMaxFrame: tlSt.safeMaxFrame,
        paletteCommandsOk: true
      };

      /* 11c. Phase 7 From-Scratch Visual Creation Studios (Worlds, HUD, Enemy, Weapon, FX) */
      var camSelEl = byId('viewportCameraSelect');
      var hasWalkOpt = !!(camSelEl && camSelEl.querySelector('option[value="walk"]'));
      if (!hasWalkOpt) {
        throw new Error('Missing Walk (83u Eye) option on #viewportCameraSelect');
      }
      var walkCamSt = await viewport.setCameraView('walk');
      if (!walkCamSt || walkCamSt.camView !== 'walk') {
        throw new Error('Walk (83u Eye) camera preset failed to activate');
      }
      await viewport.setCameraView('perspective');

      await openStudioTabForDomain('world', 'blockout');
      await waitFrames(10);
      var worldBrushCells = document.querySelectorAll('#workbenchMount [data-add-brush]').length;
      var worldVolCells = document.querySelectorAll('#workbenchMount [data-add-vol]').length;
      var worldViewMapBtn = byId('wbwd-view-map');
      if (worldBrushCells < 6 || worldVolCells < 7 || !worldViewMapBtn) {
        throw new Error('Phase 7 World Builder Blockout & Volumes missing creation controls');
      }
      var terrainTabBtn = document.querySelector('#workbenchMount [data-wmode="terrain"]');
      if (!terrainTabBtn) throw new Error('Missing Terrain mode tab in World Builder');
      terrainTabBtn.click();
      await waitFrames(8);
      var sculptToolCount = document.querySelectorAll('#workbenchMount [data-sculpt-op]').length;
      if (sculptToolCount < 7) {
        throw new Error('Expected 7 Terrain Sculpt & Paint tools, got ' + sculptToolCount);
      }

      await openStudioTabForDomain('hud', 'hud');
      await waitFrames(10);
      var hudStageEl = byId('wbhudStageWrap');
      var hudStageH = hudStageEl ? hudStageEl.getBoundingClientRect().height : 0;
      var hudViewCodeBtn = byId('wbhudViewCodeBtn');
      if (hudStageH < 300 || !hudViewCodeBtn) {
        throw new Error('Phase 7 WYSIWYG HUD stage must be >= 300px tall with View HUD Code (got ' + hudStageH + 'px)');
      }

      await openStudioTabForDomain('md6', 'composer');
      await waitFrames(10);
      var enemyCompBtn = document.querySelector('#workbenchMount [data-tab="composer"]');
      var enemyViewDeclBtn = byId('wbmd6-view-decl');
      if (!enemyCompBtn || !enemyViewDeclBtn) {
        throw new Error('Phase 7 Enemy & Projectile Composer missing Composer sub-view or View Decl');
      }

      await openStudioTabForDomain('weapons', 'feel');
      await waitFrames(10);
      var spreadSvgEl = byId('wbwSpreadSvg');
      var recoilSvgEl = byId('wbwRecoilSvg');
      var wpnViewDeclBtn = byId('btnWbwViewDecl');
      if (!spreadSvgEl || !recoilSvgEl || !wpnViewDeclBtn) {
        throw new Error('Phase 7 Weapon Feel studio missing spread/recoil SVGs or View Decl');
      }

      await openStudioTabForDomain('material', 'composer', 'fx');
      byId('btnMatFxParticles').click();
      await waitFrames(10);
      var fxFieldSvg = byId('wbmfVectorFieldSvg');
      var fxViewFgaBtn = byId('wbmfFxViewFgaBtn');
      if (!fxFieldSvg || !fxViewFgaBtn) {
        throw new Error('Phase 7 FX & Vector-Field Composer missing field visualizer or View .fga');
      }
      byId('btnMatFxMaterial').click();

      var p7Items = paletteItems();
      var hasP7World = p7Items.some(function (x) { return x.label === 'Open 3D World & Terrain Builder'; });
      var hasP7Hud = p7Items.some(function (x) { return x.label === 'Open WYSIWYG HUD & 3D Screen Designer'; });
      var hasP7Enemy = p7Items.some(function (x) { return x.label === 'Open Enemy & Projectile Composer'; });
      var hasP7Wpn = p7Items.some(function (x) { return x.label === 'Open Weapon Spread & Recoil Studio'; });
      var hasP7Fx = p7Items.some(function (x) { return x.label === 'Open Particle & Vector-Field FX Composer'; });
      if (!hasP7World || !hasP7Hud || !hasP7Enemy || !hasP7Wpn || !hasP7Fx) {
        throw new Error('Missing Phase 7 studio entries in Ctrl+K Command Palette');
      }
      receipt.phase7Studios = {
        walkCamera83uOk: true,
        worldBrushTools: worldBrushCells,
        worldVolumeTools: worldVolCells,
        terrainSculptTools: sculptToolCount,
        hudStageHeightPx: Math.round(hudStageH),
        enemyComposerOk: true,
        weaponSpreadRecoilOk: true,
        fxVectorFieldOk: true,
        paletteStudiosOk: true
      };

      /* 12. Zero-Robot Empty Stage, Real 3D Asset WebGL2 Rendering, All 10 Passes & 30-Step Orbit Perf */
      var non3dFile = state.files.some(function (f) { return f.path === 'mod.json'; }) ? 'mod.json' : '';
      var emptyTextTris = 0;
      var emptyTextLabel = 'Empty stage';
      if (non3dFile) {
        await viewport.setWorldActive(false);
        var modJsonVp = await viewport.setTargetAsset(non3dFile, true);
        emptyTextTris = modJsonVp.tris;
        emptyTextLabel = modJsonVp.statusLabel;
        if (modJsonVp.tris !== 0 || modJsonVp.hasSubject || modJsonVp.statusLabel !== 'Empty stage') {
          throw new Error('Non-3D file mod.json spawned fake geometry instead of Empty stage: ' + JSON.stringify(modJsonVp));
        }
      }

      /* Verify model-less entity .decl shows 0 tris ("No model assigned") instead of fake robot */
      var unlinkedDeclTris = -1;
      var unlinkedDeclLabel = '';
      if (targetDecl) {
        activateTab('file:' + targetDecl.toLowerCase());
        setTabViewMode('split');
        var declVp = await viewport.setTargetAsset(targetDecl, true);
        unlinkedDeclTris = declVp.tris;
        unlinkedDeclLabel = declVp.statusLabel;
        if (state.savedContent.indexOf('model') === -1 && declVp.tris !== 0) {
          throw new Error('Model-less entity .decl spawned fake robot geometry: ' + JSON.stringify(declVp));
        }
      }

      /* Select a real 3D mesh asset (.bmodel / .bmd6model / .obj / .glb) or material preview */
      var real3dAsset = '';
      for (var rfi = 0; rfi < state.files.length; rfi++) {
        var rfp = state.files[rfi].path;
        if (/\.(bmodel|bmd6model|obj|glb|gltf)$/i.test(rfp)) {
          real3dAsset = rfp;
          if (/\.bmodel$/i.test(rfp)) break;
        }
      }
      if (!real3dAsset) {
        for (var mfi = 0; mfi < state.files.length; mfi++) {
          if (/^materials\/.*\.decl$/i.test(state.files[mfi].path)) {
            real3dAsset = state.files[mfi].path;
            break;
          }
        }
      }
      var realAssetTris = 0;
      var realAssetSource = '';
      if (real3dAsset) {
        var load3dP = waitForKind('fileLoaded', 5000);
        post({ cmd: 'readFile', relPath: real3dAsset });
        await load3dP;
        setTabViewMode('split');
        var realVp = await viewport.setDebugMode(0);
        realAssetTris = realVp.tris;
        realAssetSource = realVp.source;
        if (realVp.tris <= 0 || !realVp.nonBlank || !realVp.hasSubject) {
          throw new Error('Real 3D asset failed to render geometry in WebGL2: ' + real3dAsset + ' -> ' + JSON.stringify(realVp));
        }
        if (state.hasScreenshotDir) {
          var realShot = dark ? 'doomforge_webgl_asset_dark.png' : 'doomforge_webgl_asset_light.png';
          await captureNamedScreenshot(realShot);
          receipt.screenshotsCaptured.push(realShot);
        }
      }
      receipt.zeroRobotGate = {
        modJsonTris: emptyTextTris,
        modJsonLabel: emptyTextLabel,
        unlinkedDeclTris: unlinkedDeclTris,
        unlinkedDeclLabel: unlinkedDeclLabel,
        real3dAsset: real3dAsset,
        realAssetTris: realAssetTris,
        realAssetSource: realAssetSource,
        zeroRobotOk: (emptyTextTris === 0) && (!real3dAsset || realAssetTris > 0)
      };

      var passSel = byId('viewportPassSelect');
      var modesToTest = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9];
      for (var mi = 0; mi < modesToTest.length; mi++) {
        passSel.value = String(modesToTest[mi]);
        var stMode = await viewport.setDebugMode(modesToTest[mi]);
        receipt.viewportModes.push(stMode);
        if (!stMode.nonBlank) {
          throw new Error('Viewport rendered blank frame in shading pass ' + modesToTest[mi]);
        }
        if (modesToTest[mi] === 7 && dark && state.hasScreenshotDir && real3dAsset) {
          await viewport.setOverlay('wire', true);
          await captureNamedScreenshot('doomforge_webgl_normals_wire_dark.png');
          receipt.screenshotsCaptured.push('doomforge_webgl_normals_wire_dark.png');
          await viewport.setOverlay('wire', false);
        }
      }
      await viewport.setDebugMode(0);

      /* 30-step interactive camera orbit WebGL2 performance & zero-HTTP-fetch gate */
      var preOrbit = viewport.getStats();
      if (preOrbit.backend !== 'webgl2') {
        throw new Error('Expected hardware-accelerated WebGL2 backend, got ' + preOrbit.backend);
      }
      var orbitMaxMs = 0.0;
      var orbitSumMs = 0.0;
      var checksumsSeen = {};
      for (var oi = 0; oi < 30; oi++) {
        var ost = await viewport.orbitDelta(7.5, (oi % 2 === 0) ? 1.1 : -1.1);
        if (ost.lastFrameMs > orbitMaxMs) orbitMaxMs = ost.lastFrameMs;
        orbitSumMs += ost.lastFrameMs;
        checksumsSeen[String(ost.checksum)] = true;
      }
      var postOrbit = viewport.getStats();
      var rgbaDuringOrbit = postOrbit.rgbaFetchCount - preOrbit.rgbaFetchCount;
      var sceneDuringOrbit = postOrbit.sceneFetchCount - preOrbit.sceneFetchCount;
      var orbitAvgMs = orbitSumMs / 30.0;
      var orbitBudgetAvg = postOrbit.softwareRenderer ? 40.0 : 8.0;
      var orbitBudgetMax = postOrbit.softwareRenderer ? 150.0 : 12.0;
      receipt.webglPerf = {
        backend: postOrbit.backend,
        renderer: postOrbit.renderer || '',
        softwareRenderer: !!postOrbit.softwareRenderer,
        orbitSteps: 30,
        avgFrameMs: Math.round(orbitAvgMs * 1000) / 1000,
        maxFrameMs: Math.round(orbitMaxMs * 1000) / 1000,
        totalRgbaFetches: postOrbit.rgbaFetchCount,
        rgbaFetchesDuringOrbit: rgbaDuringOrbit,
        sceneFetchesDuringOrbit: sceneDuringOrbit,
        distinctFrameChecksums: Object.keys(checksumsSeen).length,
        webglPerfOk: postOrbit.backend === 'webgl2' && postOrbit.rgbaFetchCount === 0 &&
                     rgbaDuringOrbit === 0 && sceneDuringOrbit === 0 && orbitAvgMs < orbitBudgetAvg && orbitMaxMs < orbitBudgetMax
      };
      if (!receipt.webglPerf.webglPerfOk) {
        throw new Error('WebGL2 30-step camera orbit performance gate failed: ' + JSON.stringify(receipt.webglPerf));
      }

      var topSt = await viewport.setCameraView('top');
      await viewport.setOverlay('wire', true);
      var wireSt = await viewport.setOverlay('sockets', true);
      await viewport.setOverlay('wire', false);
      await viewport.setOverlay('sockets', false);
      var perspSt = await viewport.setCameraView('perspective');
      receipt.viewportExtras = {
        topNonBlank: !!topSt.nonBlank,
        wireNonBlank: !!wireSt.nonBlank,
        perspectiveSource: perspSt.source,
        tris: perspSt.tris,
        viewportExtrasOk: !!topSt.nonBlank && !!wireSt.nonBlank && perspSt.camView === 'perspective'
      };
      if (!receipt.viewportExtras.viewportExtrasOk) {
        throw new Error('Viewport camera/overlay check failed: ' + JSON.stringify(receipt.viewportExtras));
      }

      if (targetDecl) {
        activateTab('file:' + targetDecl.toLowerCase());
        setTabViewMode('split');
      }

      /* 13. File / Tools / View menus & focused modals */
      byId('menuBtnTools').click();
      if (byId('menu-tools').hidden) throw new Error('Tools menu popup did not open');
      byId('menuToolsBudget').click();
      if (byId('budgetModal').getAttribute('aria-hidden') === 'true') {
        throw new Error('Budget & Engine Pools modal did not open');
      }
      var poolRows = document.querySelectorAll('#budgetPoolsTbody tr').length;
      if (poolRows < 12) {
        throw new Error('Expected 12 rows in Budget & Engine Pools table, got ' + poolRows);
      }
      modals.closeBudgetModal();

      byId('menuBtnFile').click();
      var impDetP = waitForKind('importerResult', 5000);
      byId('menuFileImportAsset').click();
      await impDetP;
      var impGameCount = byId('impGameKind') ? byId('impGameKind').options.length : 0;
      if (impGameCount !== 2) {
        throw new Error('Expected 2 source options (DCC + DOOM 2016) in Import Asset modal without cross-game mounts, got ' + impGameCount);
      }
      modals.closeImportAssetModal();

      byId('menuBtnFile').click();
      byId('menuFileNewMod').click();
      var tplCount = byId('nmTemplate') ? byId('nmTemplate').options.length : 0;
      if (dark && state.hasScreenshotDir) {
        await waitFrames(80);
        await captureNamedScreenshot('doomforge_clean_newmod_dark.png');
        receipt.screenshotsCaptured.push('doomforge_clean_newmod_dark.png');
      }
      modals.closeNewModModal();
      if (tplCount !== 7) {
        throw new Error('Expected 7 templates in New Mod modal, got ' + tplCount);
      }

      byId('menuBtnView').click();
      if (byId('menu-view').hidden) throw new Error('View menu popup did not open');
      byId('menuViewProblems').click();
      byId('menuBtnView').click();
      byId('menuViewProblems').click();

      /* Backdrop click-to-dismiss parity with Snapmap+ modals */
      byId('menuSettingsBtn').click();
      var smOverlay = byId('settingsModal');
      if (!smOverlay || smOverlay.getAttribute('aria-hidden') !== 'false') {
        throw new Error('Settings modal did not open for backdrop dismissal test');
      }
      smOverlay.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
      if (smOverlay.getAttribute('aria-hidden') !== 'true') {
        throw new Error('Clicking modal backdrop did not close Settings modal');
      }
      receipt.menusChecked = true;

      /* 14. Ctrl+K command palette: open, fuzzy-navigate to a view, quick-open a file, Escape */
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true, bubbles: true, cancelable: true }));
      await waitFrames(40);
      var palOpen = palette.isOpen() && palette.results().length > 0;
      if (dark && state.hasScreenshotDir) {
        await captureNamedScreenshot('doomforge_clean_cmdpalette_dark.png');
        receipt.screenshotsCaptured.push('doomforge_clean_cmdpalette_dark.png');
      }
      var cin = byId('cmdkInput');
      cin.value = 'world & terrain';
      cin.dispatchEvent(new Event('input', { bubbles: true }));
      var firstHit = palette.results()[0] ? palette.results()[0].label : '';
      cin.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
      await waitFrames(30);
      var navOk = !palette.isOpen() && state.activeDomain === 'world';

      var fileOk = true;
      if (targetDecl) {
        openPalette('');
        await waitFrames(10);
        cin.value = targetDecl.slice(targetDecl.lastIndexOf('/') + 1).replace(/\.decl$/i, '');
        cin.dispatchEvent(new Event('input', { bubbles: true }));
        cin.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
        await waitFrames(20);
        fileOk = (state.openRelPath === targetDecl);
      }
      openPalette('');
      await waitFrames(10);
      cin.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
      var escOk = !palette.isOpen();
      openPalette('');
      await waitFrames(10);
      byId('btnCloseCmdk').click();
      var closeBtnOk = !palette.isOpen();
      receipt.palette = {
        paletteOpenOk: palOpen,
        firstHit: firstHit,
        paletteNavOk: navOk,
        paletteFileOk: fileOk,
        paletteEscOk: escOk,
        paletteCloseBtnOk: closeBtnOk
      };
      if (!palOpen || !navOk || !fileOk || !escOk || !closeBtnOk) {
        throw new Error('Command palette check failed: ' + JSON.stringify(receipt.palette));
      }

      /* 15. Settings left-rail modal (flat hairline rows) + Screenshot */
      byId('menuSettingsBtn').click();
      if (byId('settingsModal').getAttribute('aria-hidden') === 'true') {
        throw new Error('Settings modal did not open');
      }
      var card = document.querySelector('#settingsModal .settings-group-card');
      var cardRadius = card ? getComputedStyle(card).borderTopLeftRadius : '0px';
      var cardBorderL = card ? getComputedStyle(card).borderLeftWidth : '0px';
      if (cardRadius !== '0px' || cardBorderL !== '0px') {
        throw new Error('Settings groups must be flat hairline rows (radius ' + cardRadius + ', border ' + cardBorderL + ')');
      }
      await waitFrames(120);
      if (dark && state.hasScreenshotDir) {
        await captureNamedScreenshot('doomforge_clean_settings_dark.png');
        receipt.screenshotsCaptured.push('doomforge_clean_settings_dark.png');
      }
      modals.switchSettingsCategory('paths');
      modals.switchSettingsCategory('verification');
      modals.switchSettingsCategory('rendering');
      modals.closeSettingsModal();
      receipt.modalsChecked = true;

      /* 16. Standalone Save Mod As RPC verification (no cross-product pipes) */
      receipt.standaloneSaveAs = { tested: false };
      if (dark && state.modDir) {
        var saveP = waitForKind('saveModAsResult', 8000);
        post({ cmd: 'saveModAs', dstDir: state.modDir + '_clean_export', clean: true, switchWorkspace: false });
        var saveRes = await saveP;
        receipt.standaloneSaveAs = { tested: true, ok: !!saveRes.ok, clean: !!saveRes.clean, filesCopied: saveRes.filesCopied || 0 };
      }

      /* 17. Phase 7 1440x900 visual verification screenshots */
      if (state.hasScreenshotDir) {
        await openStudioTabForDomain('world', 'blockout');
        await waitFrames(40);
        var p7WorldSt = await viewport.requestFrame();
        if (!p7WorldSt.worldActive || p7WorldSt.tris <= 0 || !p7WorldSt.nonBlank) {
          throw new Error('Worlds tab dark/light post-pipe render must have tris > 0, got: ' + JSON.stringify(p7WorldSt));
        }
        receipt.worldsViewportOk = true;
        receipt.worldsViewportTris = p7WorldSt.tris;
        await captureNamedScreenshot(dark ? 'doomforge_phase7_world_dark.png' : 'doomforge_phase7_world_light.png');
        if (!dark) {
          var tBtn2 = document.querySelector('#workbenchMount [data-wmode="terrain"]');
          if (tBtn2) { tBtn2.click(); await waitFrames(8); await captureNamedScreenshot('doomforge_phase7_terrain_light.png'); }
        }
        await openStudioTabForDomain('hud', 'hud');
        await waitFrames(8);
        await captureNamedScreenshot(dark ? 'doomforge_phase7_hud_dark.png' : 'doomforge_phase7_hud_light.png');
        if (dark) {
          await openStudioTabForDomain('md6', 'composer');
          await waitFrames(8);
          await captureNamedScreenshot('doomforge_phase7_enemy_dark.png');
          await openStudioTabForDomain('weapons', 'feel');
          await waitFrames(8);
          await captureNamedScreenshot('doomforge_phase7_weapon_dark.png');
          await openStudioTabForDomain('material', 'composer', 'fx');
          byId('btnMatFxParticles').click();
          await waitFrames(8);
          await captureNamedScreenshot('doomforge_phase7_fx_dark.png');
          byId('btnMatFxMaterial').click();
        }
      }

      /* 18. Phase 8 Smart Code / Decl / Lua / Map / JSON Editor UI & Intelligence Gate (Full-Width Code Mode) */
      if (!codeIntel) {
        throw new Error('window.DoomforgeCodeIntel failed to initialize');
      }
      var p8Pal = paletteItems();
      var requiredP8Labels = [
        'Trigger Code Autocomplete',
        'Go to Definition',
        'Open Playable Demon & Turret Studio',
        'Open Equipment, Powerups & Loot Studio',
        'Open 3D Terminals & Prefab Kits',
        'Open Music, Subtitles & Codex Studio',
        'Open Atmosphere & Reverb Studio',
        'Open Squadmates & Wave Director',
        'Open 4-Layer Material & Mask Painter',
        'Open Glory-Kill & Scene Choreographer',
        'Open Player Skin Weapon Matrix'
      ];
      for (var p8i = 0; p8i < requiredP8Labels.length; p8i++) {
        if (!p8Pal.some(function (it) { return it.label === requiredP8Labels[p8i]; })) {
          throw new Error('Missing Phase 8 Command Palette entry: ' + requiredP8Labels[p8i]);
        }
      }

      for (var sti1 = state.openTabs.length - 1; sti1 >= 0; sti1--) {
        if (state.openTabs[sti1].id.indexOf('studio:') === 0) closeTab(state.openTabs[sti1].id);
      }
      if (targetDecl) activateTab('file:' + targetDecl.toLowerCase());
      setTabViewMode('code');
      switchSubTab('code');
      await waitFrames(10);

      var prevOpenRel = state.openRelPath;
      var prevOpenCat = state.openCategory;
      var prevOpenEdit = state.openEditable;
      var prevSavedTxt = state.savedContent;

      var vBench = codeIntel.runVirtualBenchmark();
      if (!vBench || vBench.domLineCount > 140 || !vBench.foldedOk || !vBench.foldRoundtripIdentical || !vBench.multiLangLexOk) {
        throw new Error('Phase 8 15k virtualization / FoldProjection benchmark failed: ' + JSON.stringify(vBench));
      }

      var showcaseRel = 'scripts/playable_sentinel.lua';
      var showcaseLua = [
        'api = 1',
        '-- @df:node node_playable_possess',
        'local playable = require("playable")',
        'local function tick_demon_boom(ply, targetAi)',
        '  player.third_person_camera(ply, { dist = 165.0, fov = 95.0 })',
        '  playable.possess(ply, targetAi, { maxDurationSec = 30.0 })',
        'end',
        'on.hud_draw(function(dt)',
        '  entity.spawn("entities/sentinel_striker", { x = 0, y = 0, z = 24 })',
        '  hud.set_meter("possession_energy", 0.82)',
        'end)',
        'playable.'
      ].join('\n');

      state.breakpoints[showcaseRel] = [4];
      upsertAndActivateFileTab({
        relPath: showcaseRel,
        category: 'lua',
        editable: true,
        content: showcaseLua,
        cstFields: []
      });
      setTabViewMode('code');
      switchSubTab('code');

      codeIntel.showHoverAtLineCol(9, 4);
      await waitFrames(12);
      var hoverEl = byId('ciHoverCard');
      var hovRad = cssPx(hoverEl, 'borderTopLeftRadius');
      var hovOpen = !!codeIntel.getStats().hoverOpen;

      var cta = byId('codeTextarea');
      cta.focus();
      cta.setSelectionRange(showcaseLua.length, showcaseLua.length);
      codeIntel.triggerAutocomplete(true);
      await waitFrames(18);

      var gutBoxEl = document.querySelector('#codeEditorWrap .ce-gutter');
      var popupEl = byId('ciPopup');
      var detailEl = byId('ciPopupDetail');
      var gutW = gutBoxEl ? Math.round(gutBoxEl.getBoundingClientRect().width) : 0;
      var gutRad = cssPx(gutBoxEl, 'borderTopLeftRadius');
      var popRad = cssPx(popupEl, 'borderTopLeftRadius');
      var taFontSz = cssPx(cta, 'fontSize');
      var taLineH = cssPx(cta, 'lineHeight');
      var hlFontSz = cssPx(byId('codeHighlight'), 'fontSize');
      var hlLineH = cssPx(byId('codeHighlight'), 'lineHeight');
      var sqCount = document.querySelectorAll('#codeHighlight .ci-squiggle-warn, #codeHighlight .ci-squiggle-err').length;
      var nodeBadgeCount = document.querySelectorAll('#codeGutter [data-df-node]').length;
      var foldChevCount = document.querySelectorAll('#codeGutter .ci-can-fold').length;
      var bpDotCount = document.querySelectorAll('#codeGutter .ci-bp-dot').length;
      var realmPillCount = document.querySelectorAll('#ciPopup .ci-pill').length;
      var detailW = detailEl ? Math.round(detailEl.getBoundingClientRect().width) : 0;
      var ciSt = codeIntel.getStats();

      if (gutW !== 56 || gutRad !== '0px' || popRad !== '5px' || hovRad !== '5px' ||
          taFontSz !== '12.5px' || taLineH !== '19px' || hlFontSz !== '12.5px' || hlLineH !== '19px' ||
          !ciSt.popupOpen || ciSt.popupCount < 5 || realmPillCount < 3 || detailW !== 280 ||
          !hovOpen || sqCount < 1 || nodeBadgeCount < 1 || foldChevCount < 2 || bpDotCount < 1) {
        throw new Error('Phase 8 Smart Code Editor UI audit failed: ' + JSON.stringify({
          gutW: gutW, gutRad: gutRad, popRad: popRad, hovRad: hovRad, hovOpen: hovOpen,
          taFontSz: taFontSz, taLineH: taLineH, sqCount: sqCount,
          nodeBadgeCount: nodeBadgeCount, foldChevCount: foldChevCount, bpDotCount: bpDotCount,
          realmPillCount: realmPillCount, detailW: detailW, stats: ciSt
        }));
      }

      if (state.hasScreenshotDir) {
        var p8ShotName = dark ? 'doomforge_phase8_code_intel_dark.png' : 'doomforge_phase8_code_intel_light.png';
        await captureNamedScreenshot(p8ShotName);
        receipt.screenshotsCaptured.push(p8ShotName);
      }

      /* 18b. Non-Destructive Phase 8 VS Code IDE Pillar Smoke Verification */
      codeIntel.dismissOverlays();
      var editMenuPresent = !!byId('menuBtnEdit') && !!byId('menu-edit') &&
                            byId('menu-edit').querySelectorAll('button[role="menuitem"]').length >= 12;
      if (editMenuPresent) {
        byId('menuBtnEdit').click();
        editMenuPresent = !byId('menu-edit').hidden;
        if (!dark && state.hasScreenshotDir) {
          await waitFrames(8);
          await captureNamedScreenshot('doomforge_ide_editmenu_light.png');
          receipt.screenshotsCaptured.push('doomforge_ide_editmenu_light.png');
        }
        closeMenus();
      }
      if (!codeIntel.getStats().archetypeCount) {
        post({ cmd: 'codeIntelBootstrap' });
        await waitUntil(function () { return codeIntel.getStats().archetypeCount > 0; }, 2500);
      }
      var dynamicArchetypesHydrated = codeIntel.getStats().archetypeCount > 0;

      var mcWordIdx = showcaseLua.indexOf('local playable') + 6;
      cta.focus();
      cta.setSelectionRange(mcWordIdx, mcWordIdx);
      var mcAdded = codeIntel.addNextOccurrence();
      var mcCount = codeIntel.getCursorCount();
      var mcStatusOk = ((byId('cursorLineCol') && byId('cursorLineCol').textContent) || '').indexOf('cursors') !== -1;
      var mcCaretDomOk = document.querySelectorAll('#codeHighlight .ci-extra-caret').length >= 1;
      codeIntel.clearMultiCursors();
      var mcCollapsed = codeIntel.getCursorCount() === 1;
      var multiCursorOk = !!(mcAdded && mcCount >= 2 && mcStatusOk && mcCaretDomOk && mcCollapsed);

      var ovRulerEl = byId('ciOverviewRuler');
      var overviewRulerPresent = !!(ovRulerEl &&
                                    Math.round(ovRulerEl.getBoundingClientRect().width) === 10 &&
                                    cssPx(ovRulerEl, 'borderTopLeftRadius') === '0px');

      if (targetDecl) {
        activateTab('file:' + targetDecl.toLowerCase());
        setTabViewMode('code');
        switchSubTab('code');
        await waitFrames(8);
      }
      setSecondaryCodeOpen(true);
      await waitFrames(20);
      var secPaneEl = byId('secondaryCodePane');
      var splitOpenOk = !!(secPaneEl && !secPaneEl.hidden &&
                           secPaneEl.getBoundingClientRect().width > 160 &&
                           cssPx(secPaneEl, 'borderTopLeftRadius') === '0px' &&
                           byId('secondaryCodeTargetSelect') &&
                           byId('secondaryCodeTargetSelect').options.length >= 1);

      var searchDockTabPresent = !!byId('dockTabSearch') && !!byId('problemsSearchPane');
      if (searchDockTabPresent) {
        byId('dockTabSearch').click();
        if (byId('modSearchInput') && byId('btnModSearchRun')) {
          byId('modSearchInput').value = 'Sentinel';
          byId('btnModSearchRun').click();
        }
        await waitFrames(18);
        searchDockTabPresent = !byId('problemsSearchPane').hidden &&
                               cssPx(byId('problemsSearchPane'), 'borderTopLeftRadius') === '0px';
        if (state.hasScreenshotDir) {
          var splitShotName = dark ? 'doomforge_split_code_dark.png' : 'doomforge_split_code_light.png';
          await captureNamedScreenshot(splitShotName);
          receipt.screenshotsCaptured.push(splitShotName);
        }
        byId('dockTabProblems').click();
        setProblemsExpanded(false);
      }
      setSecondaryCodeOpen(false);
      await waitFrames(8);
      var splitCodePaneOk = splitOpenOk && !!(secPaneEl && secPaneEl.hidden);

      receipt.phase8IdePillarPass = {
        editMenuPresent: editMenuPresent,
        dynamicArchetypesHydrated: dynamicArchetypesHydrated,
        archetypeCount: codeIntel.getStats().archetypeCount,
        multiCursorOk: multiCursorOk,
        overviewRulerPresent: overviewRulerPresent,
        splitCodePaneOk: splitCodePaneOk,
        searchDockTabPresent: searchDockTabPresent
      };
      if (!receipt.phase8IdePillarPass.editMenuPresent ||
          !receipt.phase8IdePillarPass.dynamicArchetypesHydrated ||
          !receipt.phase8IdePillarPass.multiCursorOk ||
          !receipt.phase8IdePillarPass.overviewRulerPresent ||
          !receipt.phase8IdePillarPass.splitCodePaneOk ||
          !receipt.phase8IdePillarPass.searchDockTabPresent) {
        throw new Error('Phase 8 IDE Pillar check failed: ' + JSON.stringify(receipt.phase8IdePillarPass));
      }

      /* Restore clean pre-showcase buffer, verify closing all tabs enters Option B empty workspace, then restore primary tab */
      delete state.breakpoints[showcaseRel];
      codeIntel.dismissOverlays();
      state.openRelPath = prevOpenRel;
      state.openCategory = prevOpenCat;
      state.openEditable = prevOpenEdit;
      state.savedContent = prevSavedTxt;
      renderBreadcrumb();
      codeIntel.setDocument(prevOpenRel, prevSavedTxt, { category: prevOpenCat, editable: prevOpenEdit });
      setDirtyState(false);

      while (state.openTabs.length > 0) {
        closeTab(state.openTabs[0].id);
      }
      await waitFrames(8);
      if (byId('emptyWorkspaceState').hidden || !byId('docTabstripBar').hidden || !byId('btnEmptyAddToMod')) {
        throw new Error('Closing all open tabs did not enter Option B empty workspace state');
      }
      if (targetDecl) {
        var finalOpenP = waitForKind('fileLoaded', 5000);
        post({ cmd: 'readFile', relPath: targetDecl });
        await finalOpenP;
      }
      receipt.openRelPath = state.openRelPath;

      receipt.phase8CodeIntel = {
        codeIntelMounted: true,
        gutterWidthPx: gutW,
        gutterRadius: gutRad,
        popupRadius: popRad,
        hoverRadius: hovRad,
        fontSize: taFontSz,
        lineHeight: taLineH,
        popupCount: ciSt.popupCount,
        detailFlyoutWidthPx: detailW,
        realmPillCount: realmPillCount,
        squiggleCount: sqCount,
        nodeBadgeCount: nodeBadgeCount,
        foldChevronCount: foldChevCount,
        bpDotCount: bpDotCount,
        phase8PaletteOk: true,
        virtualBench: vBench
      };

      receipt.ok = true;
    } catch (err) {
      receipt.ok = false;
      receipt.error = String(err && err.message ? err.message : err);
    }

    post(receipt);
  }

  /* -------------------------------------------------------------------------
   * Host Message Router
   * ------------------------------------------------------------------------- */
  var smokeStarted = false;

  function onHostMessage(msg) {
    if (!msg || typeof msg !== 'object') return;

    if (msg.kind === 'initState') {
      state.headlessSmoke = !!msg.headlessSmoke;
      state.hasScreenshotTarget = !!msg.hasScreenshotTarget;
      state.hasScreenshotDir = !!msg.hasScreenshotDir;
      state.installedMods = msg.installedMods || [];
      applyWindowState(!!msg.maximized);
      applyThemeUi(msg.theme || 'dark', false);
      modals.setTemplates(msg.templates || []);
      modals.syncHostInfo(msg);
      modals.setInstalledMods(state.installedMods, state.modDir, msg.modsRoot || '');

      if (byId('verText')) byId('verText').textContent = 'Doomforge ' + (msg.version || '');
      renderActiveModHeader();
      syncWorkspaceStageLayout();
      post({ cmd: 'codeIntelBootstrap' });

      if (state.headlessSmoke && !msg.hasInitialProject && !smokeStarted) {
        smokeStarted = true;
        setTimeout(runEmptyLaunchHeadlessSmoke, 80);
      }
    }
    else if (msg.kind === 'windowState') {
      applyWindowState(!!msg.maximized);
    }
    else if (msg.kind === 'projectOpened' || msg.kind === 'projectTreeUpdated') {
      state.modDir = msg.modDir || '';
      state.modName = msg.modName || '';
      state.modSalt = msg.modSalt || '';
      state.undoCount = msg.undoCount || 0;
      state.files = msg.files || [];
      if (msg.kind === 'projectOpened') {
        state.expandedFolders = {};
        state.collapsedAssetGroups = {};
        state.expandedUnits = {};
        state.pendingUnitFileLoad = null;
        state.pendingExplicitFileOpen = '';
        state.justOpenedProject = true;
        state.unitHashPending = false;
        state.openTabs = [];
        state.activeTabId = '';
        state.lastSimResult = null;
        state.simRunning = false;
        state.openRelPath = '';
        state.openEditable = false;
        state.savedContent = '';
        state.cstFields = [];
        var eta = byId('codeTextarea');
        if (eta) { eta.value = ''; eta.readOnly = true; }
        setDirtyState(false);
        syncEditorHeader();
        mountCstTypedInspector([]);
      }
      renderActiveModHeader();
      applyUnitCatalog(msg.unitCatalog, false);
      if (Array.isArray(msg.proposals)) renderProposals(msg.proposals);
      syncWorkspaceStageLayout();
      if (msg.kind === 'projectOpened') {
        if (vscript) vscript.onProjectOpened();
        if (timeline) timeline.onProjectOpened();
        if (state.modDir) {
          logOutput('Opened workspace ' + (state.modName || '') + ' (' + state.modDir + ')', '');
        }
      } else {
        var actNow = getActiveTab();
        if (actNow && actNow.domain === 'manifest' && actNow.viewMode === 'visual') {
          renderModOverviewStage(actNow);
        } else if (actNow && actNow.kind === 'sandbox') {
          renderSandboxStage();
        }
        viewport.invalidateScene(false);
      }

      if (state.headlessSmoke && !smokeStarted && msg.kind === 'projectOpened') {
        smokeStarted = true;
        setTimeout(runHeadlessSmokeSuite, 80);
      }
    }
    else if (msg.kind === 'installedModsList') {
      state.installedMods = msg.installedMods || [];
      modals.setInstalledMods(state.installedMods, state.modDir);
    }
    else if (msg.kind === 'projectCreated') {
      if (msg.ok) {
        modals.closeNewModModal();
        toast('Created mod workspace.', 'ok');
      } else {
        var st = byId('nmStatus');
        if (st) { st.textContent = msg.error || 'Creation failed.'; st.className = 'st-modal-status err'; }
      }
    }
    else if (msg.kind === 'unitCatalogResult') {
      applyUnitCatalog(msg.catalog, !!msg.computeHashes);
    }
    else if (msg.kind === 'fileLoaded') {
      var loadedRel = normalizeTreePath(msg.relPath || '');
      var loadedLow = loadedRel.toLowerCase();
      /* Sync any clean cached memberBuffers on open unit tabs */
      for (var uti = 0; uti < state.openTabs.length; uti++) {
        var ut = state.openTabs[uti];
        if (ut.kind === 'unit' && ut.memberBuffers && ut.memberBuffers[loadedLow] && !ut.memberBuffers[loadedLow].dirty) {
          ut.memberBuffers[loadedLow].savedContent = msg.content != null ? String(msg.content) : '';
          ut.memberBuffers[loadedLow].content = ut.memberBuffers[loadedLow].savedContent;
          ut.memberBuffers[loadedLow].category = msg.category || ut.memberBuffers[loadedLow].category;
          ut.memberBuffers[loadedLow].editable = !!msg.editable;
          ut.memberBuffers[loadedLow].cstFields = Array.isArray(msg.cstFields) ? msg.cstFields.slice() : [];
        }
      }

      if (state.pendingExplicitFileOpen && state.pendingExplicitFileOpen === loadedLow) {
        state.pendingExplicitFileOpen = '';
        state.justOpenedProject = false;
        upsertAndActivateFileTab(msg);
      } else if (state.pendingUnitFileLoad && state.pendingUnitFileLoad.relPath === loadedLow) {
        var pendingUTab = findExactTab(state.pendingUnitFileLoad.tabId);
        state.pendingUnitFileLoad = null;
        state.justOpenedProject = false;
        if (pendingUTab && pendingUTab.kind === 'unit') {
          var liveU = findUnitByRoot(pendingUTab.unitRoot) || {
            root: pendingUTab.unitRoot,
            kind: pendingUTab.unitKind,
            group: pendingUTab.unitGroup,
            domain: pendingUTab.domain,
            title: pendingUTab.title,
            primaryFile: pendingUTab.primaryFile,
            modelFile: pendingUTab.modelFile,
            members: pendingUTab.members,
            fileCount: pendingUTab.fileCount,
            byteSize: pendingUTab.byteSize,
            hash: pendingUTab.hash,
            pointerCount: pendingUTab.pointerCount
          };
          createOrUpdateUnitTabFromMsg(liveU, msg);
        } else {
          upsertAndActivateFileTab(msg);
        }
      } else if (state.justOpenedProject) {
        state.justOpenedProject = false;
        var bootUnit = findUnitByPrimaryFile(loadedRel);
        if (bootUnit) {
          createOrUpdateUnitTabFromMsg(bootUnit, msg);
        } else {
          upsertAndActivateFileTab(msg);
        }
      } else if (getActiveTab() && getActiveTab().kind === 'unit' &&
                 normalizeTreePath(getActiveTab().relPath || '').toLowerCase() === loadedLow) {
        var curUTab = getActiveTab();
        var curU = findUnitByRoot(curUTab.unitRoot) || {
          root: curUTab.unitRoot,
          kind: curUTab.unitKind,
          group: curUTab.unitGroup,
          domain: curUTab.domain,
          title: curUTab.title,
          primaryFile: curUTab.primaryFile,
          modelFile: curUTab.modelFile,
          members: curUTab.members,
          fileCount: curUTab.fileCount,
          byteSize: curUTab.byteSize,
          hash: curUTab.hash,
          pointerCount: curUTab.pointerCount
        };
        createOrUpdateUnitTabFromMsg(curU, msg);
      } else {
        upsertAndActivateFileTab(msg);
      }
    }
    else if (msg.kind === 'fileSaved' || msg.kind === 'cstPatchResult') {
      state.undoCount = typeof msg.undoCount === 'number' ? msg.undoCount : state.undoCount;
      if (msg.ok) {
        var savedRelNorm = normalizeTreePath(msg.relPath || state.openRelPath);
        var savedRelLow = savedRelNorm.toLowerCase();
        var savedTab = findExactTab('file:' + savedRelLow) || findTab('file:' + savedRelLow);
        if (savedTab && codeIntel && savedTab.id === state.activeTabId &&
            normalizeTreePath(savedTab.relPath || '').toLowerCase() === savedRelLow) {
          savedTab.savedContent = codeIntel.getCanonicalText();
          savedTab.content = savedTab.savedContent;
          if (savedTab.kind === 'unit' && savedTab.memberBuffers && savedTab.memberBuffers[savedRelLow]) {
            savedTab.memberBuffers[savedRelLow].savedContent = savedTab.savedContent;
            savedTab.memberBuffers[savedRelLow].content = savedTab.savedContent;
            savedTab.memberBuffers[savedRelLow].dirty = false;
          }
          savedTab.dirty = (savedTab.kind === 'unit') ? anyUnitMemberDirty(savedTab) : false;
          state.savedContent = savedTab.savedContent;
        }
        setDirtyState(false);
        requestUnitCatalogRefresh(state.activeSubTab === 'closure');
        logOutput((msg.kind === 'cstPatchResult' ? 'Updated ' + (msg.keyPath || 'property') + ' in ' : 'Saved ') + (msg.relPath || ''), 'ok');
        if (!state.headlessSmoke) toast('Saved ' + (msg.relPath || ''), 'ok');
      } else if (msg.error) {
        logOutput(msg.error, 'err');
        toast(msg.error, 'err');
      }
    }
    else if (msg.kind === 'undoRedoResult') {
      state.undoCount = typeof msg.undoCount === 'number' ? msg.undoCount : state.undoCount;
      if (msg.ok) requestUnitCatalogRefresh(state.activeSubTab === 'closure');
      logOutput(msg.ok ? ((msg.op === 'undo' ? 'Undo: ' : 'Redo: ') + (msg.relPath || 'workspace')) : (msg.message || 'Nothing to ' + msg.op), msg.ok ? '' : 'warn');
      if (!state.headlessSmoke) {
        toast(msg.ok ? ((msg.op === 'undo' ? 'Undid edit on ' : 'Redid edit on ') + (msg.relPath || 'workspace')) : (msg.message || 'Nothing to ' + msg.op), msg.ok ? 'ok' : 'warn');
      }
    }
    else if (msg.kind === 'verifyResult') {
      renderVerifyResult(msg);
      if (getActiveTab() && getActiveTab().kind === 'sandbox') renderSandboxStage();
    }
    else if (msg.kind === 'quickFixResult') {
      if (msg.ok) requestUnitCatalogRefresh(state.activeSubTab === 'closure');
      logOutput('Quick-Fix: applied ' + (msg.fixesApplied || 0) + ' fix(es); re-check ' + (msg.passedAfter ? 'passed' : 'still has issues') +
        (typeof msg.warmMs === 'number' ? ' in ' + msg.warmMs.toFixed(1) + ' ms' : ''), msg.passedAfter ? 'ok' : 'warn');
      if (!state.headlessSmoke && msg.ok) {
        toast('Applied ' + msg.fixesApplied + ' automatic fix(es).', 'ok');
      }
    }
    else if (msg.kind === 'stockSearchResult') {
      state.stockItems = msg.items || [];
      state.stockHasInstall = !!msg.hasDoomInstall;
    }
    else if (msg.kind === 'stockInspectResult') {
      var stockPath = msg.resourcePath || '';
      var stockText = (msg.sha256 ? '// Archive: ' + msg.container + ' | SHA-256: ' + msg.sha256 + ' | Bytes: ' + msg.size + '\n' : '') + (msg.preview || '');
      openStockTab(stockPath, stockText, {
        stockPath: stockPath,
        canOverride: /\.decl$/i.test(stockPath),
        policy: /\.decl$/i.test(stockPath) ? 'edit' : 'read',
        container: msg.container || 'gameresources',
        sha256: msg.sha256 || '',
        size: msg.size || 0
      });
    }
    else if (msg.kind === 'codeIntelCompilePreviewResult') {
      if (msg.targetPane === 'split') {
        if (state.secondaryCode.open && state.secondaryCode.target === '__compiled__') {
          if (msg.ok) {
            var splitHdr = '// Lowered DOOM 2016 ' + (msg.declType || 'decl');
            if (msg.notes) splitHdr += ' | ' + String(msg.notes).replace(/\r?\n/g, ' | ');
            splitHdr += '\n';
            renderSecondaryCodeBuffer(splitHdr + (msg.compiledText || ''), msg.relPath || 'compiled.decl', 'decl', false, msg.declType ? ('DOOM 2016 ' + msg.declType) : 'Compiled preview');
          } else {
            renderSecondaryCodeBuffer('// Format-2 Compile Diagnostic:\n// ' + String(msg.error || 'Compilation failed').replace(/\r?\n/g, '\n// ') + '\n', 'compiled.decl', 'decl', false, 'Compile error');
          }
        }
      } else if (msg.ok) {
        var notesHdr = '';
        if (msg.notes) notesHdr += '// Notes: ' + String(msg.notes).replace(/\r?\n/g, ' | ') + '\n';
        openCompiledTab(msg.relPath || state.openRelPath, notesHdr + (msg.compiledText || ''), msg.engineRequestPath || '');
      } else {
        logOutput('Compile preview (' + (msg.relPath || '') + '): ' + (msg.error || 'failed'), 'err');
        if (!state.headlessSmoke) toast(msg.error || 'Could not compile Format-2 declaration.', 'err');
      }
    }
    else if (msg.kind === 'secondaryFileLoaded') {
      var secRel = normalizeTreePath(msg.relPath || '');
      if (state.secondaryCode.open && state.secondaryCode.target !== '__compiled__' &&
          normalizeTreePath(state.secondaryCode.relPath).toLowerCase() === secRel.toLowerCase()) {
        var secTxt = msg.content != null ? String(msg.content) : '';
        state.secondaryCode.relPath = secRel;
        state.secondaryCode.category = msg.category || 'text';
        state.secondaryCode.editable = !!msg.editable;
        state.secondaryCode.binaryFormat = msg.binaryFormat || '';
        state.secondaryCode.savedContent = secTxt.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
        state.secondaryCode.content = state.secondaryCode.savedContent;
        state.secondaryCode.dirty = false;
        var secMeta = (!msg.editable && msg.binaryFormat)
          ? ('Decompiled ' + String(msg.binaryFormat).toUpperCase())
          : (!msg.editable ? 'Read-only' : '');
        renderSecondaryCodeBuffer(state.secondaryCode.content, secRel, state.secondaryCode.category, state.secondaryCode.editable, secMeta);
      }
    }
    else if (msg.kind === 'secondaryFileSaved') {
      if (msg.ok) {
        var sRel = normalizeTreePath(msg.relPath || state.secondaryCode.relPath);
        var sLow = sRel.toLowerCase();
        var ta2Cur = byId('secondaryCodeTextarea');
        var savedSecBody = ta2Cur ? ta2Cur.value : state.secondaryCode.content;
        state.secondaryCode.savedContent = savedSecBody;
        state.secondaryCode.content = savedSecBody;
        state.secondaryCode.dirty = false;
        if (byId('secondaryDirtyDot')) byId('secondaryDirtyDot').hidden = true;
        if (byId('btnSaveSecondaryFile')) byId('btnSaveSecondaryFile').disabled = true;
        for (var sti = 0; sti < state.openTabs.length; sti++) {
          var stTab = state.openTabs[sti];
          if (stTab.kind === 'unit' && stTab.memberBuffers && stTab.memberBuffers[sLow]) {
            stTab.memberBuffers[sLow].savedContent = savedSecBody;
            stTab.memberBuffers[sLow].content = savedSecBody;
            stTab.memberBuffers[sLow].dirty = false;
            stTab.dirty = anyUnitMemberDirty(stTab);
          }
        }
        renderUnitMemberBar();
        renderDocTabstrip();
        requestUnitCatalogRefresh(state.activeSubTab === 'closure');
        logOutput('Saved ' + sRel, 'ok');
        if (!state.headlessSmoke) toast('Saved ' + sRel, 'ok');
      } else if (msg.error) {
        logOutput(msg.error, 'err');
        toast(msg.error, 'err');
      }
    }
    else if (msg.kind === 'codeIntelSymbolsResult') {
      var symRes = msg.result || {};
      if (symRes.ok && Array.isArray(symRes.symbols)) {
        state.paletteSymbols.relPath = normalizeTreePath(msg.relPath || state.openRelPath);
        state.paletteSymbols.symbols = symRes.symbols;
        if (typeof state.paletteSymbols.onUpdate === 'function') {
          state.paletteSymbols.onUpdate();
        }
      }
    }
    else if (msg.kind === 'codeIntelSearchModResult') {
      var smRes = msg.result || {};
      var smMatches = Array.isArray(smRes.matches) ? smRes.matches : [];
      var hdr = smRes.applied
        ? ('Replaced ' + (smRes.replacedCount || 0) + ' occurrence(s) across ' + (smRes.fileCount || 0) + ' file(s)')
        : ((smRes.matchCount != null ? smRes.matchCount : smMatches.length) + ' match(es) for `' + (smRes.query || '') + '`');
      renderGroupedModHits(hdr, smMatches, smRes.query || '');
      if (smRes.applied) {
        logOutput(hdr, 'ok');
        if (!state.headlessSmoke) toast(hdr, 'ok');
        if (state.openRelPath) post({ cmd: 'readFile', relPath: state.openRelPath });
        if (state.secondaryCode.open && state.secondaryCode.relPath) {
          post({ cmd: 'readSecondaryFile', relPath: state.secondaryCode.relPath });
        }
      }
    }
    else if (msg.kind === 'codeIntelReferencesResult') {
      var refRes = msg.result || {};
      var refs = Array.isArray(refRes.references) ? refRes.references : [];
      var symLabel = refRes.symbol || 'symbol';
      var refCnt = typeof refRes.count === 'number' ? refRes.count : refs.length;
      renderGroupedModHits('References to \'' + symLabel + '\' (' + refCnt + (refCnt === 1 ? ' match)' : ' matches)'), refs, symLabel);
    }
    else if (msg.kind === 'renderSheetResult' || msg.kind === 'bakeIconResult') {
      logOutput((msg.kind === 'bakeIconResult' ? 'Bake Toybox Icon: ' : 'Contact Sheet: ') + (msg.message || '') + (msg.outPng ? ' -> ' + msg.outPng : ''), msg.ok ? 'ok' : 'warn');
      toast(msg.message || (msg.ok ? 'Saved ' + msg.outPng : 'Operation unavailable'), msg.ok ? 'ok' : 'warn');
    }
    else if (msg.kind === 'importerResult') {
      modals.onImporterResult(msg);
    }
    else if (msg.kind === 'workbenchResult') {
      logOutput((msg.workbench || 'workbench') + ' ' + (msg.action || '') + ': ' + (msg.ok ? 'done' : (msg.error || 'failed')), msg.ok ? '' : 'err');
      if (msg.error && !state.headlessSmoke) toast(msg.error, 'err');
    }
    else if (msg.kind === 'saveModAsResult') {
      logOutput((msg.ok ? 'Saved mod folder to ' : 'Save Mod As failed: ') + (msg.ok ? (msg.dstDir || '') : (msg.message || '')), msg.ok ? 'ok' : 'err');
      if (!state.headlessSmoke) toast(msg.message || (msg.ok ? 'Saved mod folder.' : 'Save Mod As failed.'), msg.ok ? 'ok' : 'err');
    }
    else if (msg.kind === 'openModFolderResult') {
      if (!msg.ok && !state.headlessSmoke) toast('Could not open the active mod folder.', 'warn');
    }
    else if (msg.kind === 'simResult') {
      state.simRunning = false;
      state.lastSimResult = msg;
      if (getActiveTab() && getActiveTab().kind === 'sandbox') {
        renderSandboxStage();
      }
      logOutput('Play Sandbox Sim: ' + (msg.ok ? 'PASS' : 'FAIL') + ' (' + (msg.ticks || 0) + ' ticks, ' + Number(msg.elapsedMs || 0).toFixed(1) + ' ms)', msg.ok ? 'ok' : 'err');
    }
    else if (msg.kind === 'sandboxResult') {
      logOutput(msg.ok ? ('Sandbox Arena: wrote ' + (msg.preset || 'auto') + ' chamber -> ' + (msg.outRawmap || '')) : 'Sandbox Arena: could not synthesize test chamber', msg.ok ? 'ok' : 'warn');
      if (!state.headlessSmoke) {
        toast(msg.ok ? ('Synthesized sandbox arena: ' + (msg.outRawmap || '')) : 'Could not synthesize sandbox arena for active workspace.', msg.ok ? 'ok' : 'warn');
      }
    }
    else if (msg.kind === 'proposalsUpdated') {
      renderProposals(msg.proposals || []);
    }
    else if (msg.kind === 'proposalResolved') {
      logOutput((msg.accepted ? 'Accepted' : 'Rejected') + ' proposal ' + (msg.proposalId || ''), msg.ok ? 'ok' : 'err');
      renderProposals(msg.proposals || []);
      if (!state.headlessSmoke && msg.ok) {
        toast(msg.accepted ? 'Accepted proposed change.' : 'Rejected proposed change.', 'ok');
      }
    }
    else if (msg.kind === 'hostShortcut') {
      handleShortcutName(msg.key);
    }
    else if (msg.kind === 'toast') {
      toast(msg.message, msg.tone || 'info');
    }
    else if (msg.kind === 'vscriptCatalogResult' || msg.kind === 'vscriptDocsList' ||
             msg.kind === 'vscriptDocLoaded' || msg.kind === 'vscriptCompileResult' ||
             msg.kind === 'vscriptInspectResult' || msg.kind === 'timelineSubjectInfo') {
      if (vscript && msg.kind !== 'timelineSubjectInfo') vscript.onHostMessage(msg);
      if (timeline) timeline.onHostMessage(msg);
    }
    else if (msg.kind === 'worldeditScene' || msg.kind === 'worldeditSculpted' ||
             msg.kind === 'worldeditExportResult' || msg.kind === 'composerListResult' ||
             msg.kind === 'composerDocLoaded' || msg.kind === 'composerPreviewResult' ||
             msg.kind === 'composerCompileResult') {
      if (msg.kind === 'worldeditExportResult' || msg.kind === 'composerCompileResult') {
        logOutput((msg.domain || msg.roomName || 'composer') + ' compile: ' + (msg.ok ? 'done' : (msg.error || 'failed')), msg.ok ? 'ok' : 'warn');
      }
    }
    else if (msg.kind === 'codeIntelBootstrapResult' || msg.kind === 'codeIntelCompleteResult' ||
             msg.kind === 'codeIntelSigHelpResult' || msg.kind === 'codeIntelHoverResult' ||
             msg.kind === 'codeIntelDefResolved' || msg.kind === 'codeIntelStockLoaded' ||
             msg.kind === 'codeIntelStockOverridden' || msg.kind === 'codeIntelRigSymbolsResult' ||
             msg.kind === 'codeIntelFastDiags' || msg.kind === 'codeIntelFixApplied' ||
             msg.kind === 'codeIntelRenameResult' || msg.kind === 'codeIntelFormatResult') {
      if (codeIntel) codeIntel.onHostMessage(msg);
    }

    if (typeof state.wbHostListener === 'function') {
      try { state.wbHostListener(msg); } catch (e) {}
    }

    notifyWaiters(msg);
  }

  function handleShortcutName(name) {
    if (name === 'Ctrl+K') {
      if (palette.isOpen()) palette.close(); else openPalette('');
      return;
    }
    if (name === 'Ctrl+Shift+O') {
      openPalette('@');
      return;
    }
    if (name === 'Ctrl+G') {
      openPalette(':');
      return;
    }
    if (palette.isOpen()) return;
    if (name === 'Ctrl+S') {
      if (document.activeElement === byId('secondaryCodeTextarea')) saveSecondaryCodeFile();
      else saveOpenFile();
    }
    else if (name === 'Ctrl+\\') toggleSecondaryCodePane();
    else if (name === 'Ctrl+Shift+F') openModSearchDock();
    else if (name === 'Ctrl+N') modals.openAddToModModal();
    else if (name === 'Ctrl+W') { if (state.activeTabId) closeTab(state.activeTabId); }
    else if (name === 'Ctrl+Shift+P') requestCompilePreview();
    else if (name === 'Alt+1') setTabViewMode('visual');
    else if (name === 'Alt+2') setTabViewMode('split');
    else if (name === 'Alt+3') setTabViewMode('code');
    else if (name === 'Ctrl+Z') {
      if (state.activeSubTab === 'logic' && vscript && vscript.undo()) return;
      if (state.activeSubTab === 'timeline' && timeline && timeline.undo()) return;
      post({ cmd: 'undo' });
    }
    else if (name === 'Ctrl+Y') {
      if (state.activeSubTab === 'logic' && vscript && vscript.redo()) return;
      if (state.activeSubTab === 'timeline' && timeline && timeline.redo()) return;
      post({ cmd: 'redo' });
    }
    else if (name === 'Ctrl+Shift+B') runVerify();
    else if (name === 'Ctrl+B') layout.toggleExplorer();
    else if (name === 'Ctrl+J') toggleBottomDock();
    else if (name === 'F5') openSandboxTab(false);
    else if (name === 'Ctrl+Shift+S') modals.openSaveModAsModal();
  }

  /* -------------------------------------------------------------------------
   * Wire UI Controls
   * ------------------------------------------------------------------------- */
  function bindUi() {
    /* Frameless Win32 resize hit-strips (.rz), caption drag (Aero Snap), & Snapmap+ .win-controls */
    var rzStrips = document.querySelectorAll('#ideRoot > .rz[data-hit]');
    for (var rzi = 0; rzi < rzStrips.length; rzi++) {
      rzStrips[rzi].addEventListener('pointerdown', function (e) {
        if (e.button !== 0 || state.windowMaximized) return;
        e.preventDefault();
        e.stopPropagation();
        post({ cmd: 'windowNcDrag', hit: this.getAttribute('data-hit') });
      });
    }

    var btnWinMin = byId('winMin');
    var btnWinMax = byId('winMax');
    var btnWinClose = byId('winClose');
    if (btnWinMin) btnWinMin.addEventListener('click', function () { post({ cmd: 'windowControl', action: 'minimize' }); });
    if (btnWinMax) btnWinMax.addEventListener('click', function () { post({ cmd: 'windowControl', action: 'toggleMaximize' }); });
    if (btnWinClose) btnWinClose.addEventListener('click', function () { post({ cmd: 'windowControl', action: 'close' }); });

    var topBar = byId('topCommandBar');
    function isMenubarControl(el) {
      return !!(el && el.closest && el.closest('button, input, select, textarea, a, .menu, .menu-popup, .win-controls'));
    }
    if (topBar) {
      topBar.addEventListener('pointerdown', function (e) {
        if (e.button !== 0 || isMenubarControl(e.target)) return;
        closeMenus();
        post({ cmd: 'windowNcDrag', hit: 'caption' });
      });
      topBar.addEventListener('dblclick', function (e) {
        if (isMenubarControl(e.target)) return;
        e.preventDefault();
        post({ cmd: 'windowControl', action: 'toggleMaximize' });
      });
    }

    /* App menus: File, Tools, View, Settings */
    var menuLabels = document.querySelectorAll('#appMenus .menu-label[data-menu]');
    for (var mi = 0; mi < menuLabels.length; mi++) {
      menuLabels[mi].addEventListener('click', function (e) {
        e.stopPropagation();
        toggleMenu(this.getAttribute('data-menu'));
      });
      menuLabels[mi].addEventListener('mouseenter', function () {
        if (state.menuTrack) {
          openMenu(this.getAttribute('data-menu'), false);
        }
      });
      menuLabels[mi].addEventListener('keydown', function (e) {
        if (e.key === 'ArrowDown' || e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          openMenu(this.getAttribute('data-menu'), true);
        }
      });
    }

    var menuSettingsHover = byId('menuSettingsBtn');
    if (menuSettingsHover) {
      menuSettingsHover.addEventListener('mouseenter', function () {
        if (!state.menuTrack) return;
        closeMenus(true);
        this.classList.add('open');
      });
    }
    var appMenusEl = byId('appMenus');
    if (appMenusEl) {
      appMenusEl.addEventListener('mouseleave', function () {
        if (state.menuTrack && !state.openMenuId) closeMenus(false);
      });
    }

    document.addEventListener('pointerdown', function (e) {
      if ((state.openMenuId || state.menuTrack) &&
          !(e.target && e.target.closest && e.target.closest('#appMenus .menu'))) {
        closeMenus(false);
      }
    });

    var menuPopups = document.querySelectorAll('#appMenus .menu-popup');
    for (var pi = 0; pi < menuPopups.length; pi++) {
      menuPopups[pi].addEventListener('keydown', function (e) {
        if (typeof pageKeys !== 'undefined' && pageKeys.menuKey && pageKeys.menuKey(this, e, document)) {
          e.preventDefault();
          return;
        }
        if (e.key === 'Escape') {
          e.preventDefault();
          var prevId = state.openMenuId;
          closeMenus();
          var lbl = prevId ? document.querySelector('#appMenus .menu-label[data-menu="' + prevId + '"]') : null;
          if (lbl) lbl.focus();
        }
      });
    }

    /* File menu actions */
    byId('menuFileNewMod').addEventListener('click', function () { closeMenus(); modals.openNewModModal(); });
    byId('menuFileOpenMod').addEventListener('click', function () { closeMenus(); modals.openOpenModModal(); });
    if (byId('menuFileAddToMod')) byId('menuFileAddToMod').addEventListener('click', function () { closeMenus(); modals.openAddToModModal(); });
    byId('menuFileImportAsset').addEventListener('click', function () { closeMenus(); modals.openImportAssetModal(); });
    byId('menuFileSave').addEventListener('click', function () { closeMenus(); saveOpenFile(); });
    if (byId('menuFileSaveAs')) byId('menuFileSaveAs').addEventListener('click', function () { closeMenus(); modals.openSaveModAsModal(); });
    if (byId('menuFileCloseTab')) byId('menuFileCloseTab').addEventListener('click', function () { closeMenus(); if (state.activeTabId) closeTab(state.activeTabId); });
    if (byId('menuFileOpenFolder')) byId('menuFileOpenFolder').addEventListener('click', function () { closeMenus(); post({ cmd: 'openModFolder' }); });
    byId('menuFileUndo').addEventListener('click', function () {
      closeMenus();
      if (!byId('paneCode').hidden && codeIntel && typeof codeIntel.undo === 'function' && codeIntel.undo()) return;
      post({ cmd: 'undo' });
    });
    byId('menuFileRedo').addEventListener('click', function () {
      closeMenus();
      if (!byId('paneCode').hidden && codeIntel && typeof codeIntel.redo === 'function' && codeIntel.redo()) return;
      post({ cmd: 'redo' });
    });

    /* Edit menu actions */
    function ensureCodeSubTabFocused() {
      var act = getActiveTab();
      if (act && act.kind !== 'sandbox') {
        if (act.viewMode === 'visual') setTabViewMode(act.supportsSplit ? 'split' : 'code');
        if (state.activeSubTab !== 'code') switchSubTab('code');
      }
      var cta = byId('codeTextarea');
      if (cta) cta.focus();
    }
    if (byId('menuEditUndo')) byId('menuEditUndo').addEventListener('click', function () {
      closeMenus();
      if (!byId('paneCode').hidden && codeIntel && codeIntel.undo()) return;
      post({ cmd: 'undo' });
    });
    if (byId('menuEditRedo')) byId('menuEditRedo').addEventListener('click', function () {
      closeMenus();
      if (!byId('paneCode').hidden && codeIntel && codeIntel.redo()) return;
      post({ cmd: 'redo' });
    });
    if (byId('menuEditFind')) byId('menuEditFind').addEventListener('click', function () {
      closeMenus();
      ensureCodeSubTabFocused();
      if (codeIntel) codeIntel.openFind(false);
    });
    if (byId('menuEditReplace')) byId('menuEditReplace').addEventListener('click', function () {
      closeMenus();
      ensureCodeSubTabFocused();
      if (codeIntel) codeIntel.openFind(true);
    });
    if (byId('menuEditFindInMod')) byId('menuEditFindInMod').addEventListener('click', function () {
      openModSearchDock();
    });
    if (byId('menuEditGotoSymbol')) byId('menuEditGotoSymbol').addEventListener('click', function () {
      openPalette('@');
    });
    if (byId('menuEditGotoLine')) byId('menuEditGotoLine').addEventListener('click', function () {
      openPalette(':');
    });
    if (byId('menuEditFindRefs')) byId('menuEditFindRefs').addEventListener('click', function () {
      closeMenus();
      ensureCodeSubTabFocused();
      if (codeIntel) codeIntel.findAllReferences();
    });
    if (byId('menuEditRename')) byId('menuEditRename').addEventListener('click', function () {
      closeMenus();
      ensureCodeSubTabFocused();
      if (codeIntel) codeIntel.openRenamePopover();
    });
    if (byId('menuEditAddNextOcc')) byId('menuEditAddNextOcc').addEventListener('click', function () {
      closeMenus();
      ensureCodeSubTabFocused();
      if (codeIntel) codeIntel.addNextOccurrence();
    });
    if (byId('menuEditToggleComment')) byId('menuEditToggleComment').addEventListener('click', function () {
      closeMenus();
      ensureCodeSubTabFocused();
      if (codeIntel) codeIntel.toggleLineComment();
    });
    if (byId('menuEditFormatDoc')) byId('menuEditFormatDoc').addEventListener('click', function () {
      closeMenus();
      ensureCodeSubTabFocused();
      if (codeIntel) codeIntel.formatDocument();
    });

    /* Tools menu actions */
    byId('menuToolsVerify').addEventListener('click', function () { closeMenus(); post({ cmd: 'runVerify', checkCoop: state.coopSimEnabled }); });
    if (byId('menuToolsSim')) byId('menuToolsSim').addEventListener('click', function () { closeMenus(); openSandboxTab(false); });
    if (byId('menuToolsPeekCompiled')) byId('menuToolsPeekCompiled').addEventListener('click', function () { closeMenus(); requestCompilePreview(); });
    byId('menuToolsBudget').addEventListener('click', function () { closeMenus(); modals.openBudgetModal(); });
    byId('menuToolsBakeIcon').addEventListener('click', function () { closeMenus(); post({ cmd: 'bakeIcon', targetName: state.openRelPath }); });
    byId('menuToolsContactSheet').addEventListener('click', function () { closeMenus(); post({ cmd: 'renderSheet', targetName: state.openRelPath, debugMode: viewport.getStats().debugMode }); });
    byId('menuToolsDcc').addEventListener('click', function () { closeMenus(); modals.openDccModal(); });

    /* View menu actions */
    byId('menuViewProblems').addEventListener('click', function () { closeMenus(); toggleBottomDock(); });
    byId('menuViewPalette').addEventListener('click', function () { closeMenus(); openPalette(''); });
    if (byId('menuViewModeVisual')) byId('menuViewModeVisual').addEventListener('click', function () { closeMenus(); setTabViewMode('visual'); });
    if (byId('menuViewModeSplit')) byId('menuViewModeSplit').addEventListener('click', function () { closeMenus(); setTabViewMode('split'); });
    if (byId('menuViewModeCode')) byId('menuViewModeCode').addEventListener('click', function () { closeMenus(); setTabViewMode('code'); });
    if (byId('menuViewSplitCodeRight')) byId('menuViewSplitCodeRight').addEventListener('click', function () { closeMenus(); toggleSecondaryCodePane(); });
    byId('menuViewExplorer').addEventListener('click', function () { closeMenus(); layout.toggleExplorer(); });
    byId('menuViewViewport').addEventListener('click', function () { closeMenus(); layout.toggleViewport(); });
    byId('menuViewResetLayout').addEventListener('click', function () { closeMenus(); layout.resetAll(); });
    byId('btnCommandPalette').addEventListener('click', function () { openPalette(''); });

    /* Document tabstrip & Per-tab Visual | Split | Code toolbar */
    if (byId('docTabstrip')) {
      byId('docTabstrip').addEventListener('click', function (e) {
        var closeBtn = e.target && e.target.closest ? e.target.closest('[data-close-tab]') : null;
        if (closeBtn) {
          e.stopPropagation();
          closeTab(closeBtn.getAttribute('data-close-tab'));
          return;
        }
        var tabEl = e.target && e.target.closest ? e.target.closest('[data-tab-id]') : null;
        if (tabEl) {
          activateTab(tabEl.getAttribute('data-tab-id'));
        }
      });
      byId('docTabstrip').addEventListener('auxclick', function (e) {
        if (e.button !== 1) return;
        var tabEl = e.target && e.target.closest ? e.target.closest('[data-tab-id]') : null;
        if (tabEl) {
          e.preventDefault();
          closeTab(tabEl.getAttribute('data-tab-id'));
        }
      });
    }
    if (byId('btnDocTabAdd')) {
      byId('btnDocTabAdd').addEventListener('click', function () { modals.openAddToModModal(); });
    }
    if (byId('docViewModeSeg')) {
      byId('docViewModeSeg').addEventListener('click', function (e) {
        var mb = e.target && e.target.closest ? e.target.closest('[data-view-mode]') : null;
        if (mb) setTabViewMode(mb.getAttribute('data-view-mode'));
      });
    }
    if (byId('btnPeekCompiled')) {
      byId('btnPeekCompiled').addEventListener('click', requestCompilePreview);
    }
    if (byId('btnCopyStockOverride')) {
      byId('btnCopyStockOverride').addEventListener('click', function () {
        var act = getActiveTab();
        if (act && act.kind === 'stock' && act.stockMeta && act.stockMeta.stockPath) {
          post({ cmd: 'codeIntelCopyStockOverride', stockPath: act.stockMeta.stockPath });
        }
      });
    }

    /* Explorer header: Tree | Grid, Add to Mod, more-actions menu */
    byId('btnExplorerTree').addEventListener('click', function () { setExplorerMode('tree'); });
    byId('btnExplorerGrid').addEventListener('click', function () { setExplorerMode('grid'); });
    var moreBtn = byId('btnExplorerMore');
    var moreMenu = byId('explorerMoreMenu');
    function closeExplorerMenu() {
      moreMenu.hidden = true;
      moreBtn.setAttribute('aria-expanded', 'false');
    }
    moreBtn.addEventListener('click', function (e) {
      e.stopPropagation();
      var willOpen = moreMenu.hidden;
      moreMenu.hidden = !willOpen;
      moreBtn.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
      if (willOpen) {
        var first = moreMenu.querySelector('button');
        if (first) first.focus();
      }
    });
    moreMenu.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { e.preventDefault(); closeExplorerMenu(); moreBtn.focus(); }
    });
    document.addEventListener('mousedown', function (e) {
      if (!moreMenu.hidden && !moreMenu.contains(e.target) && e.target !== moreBtn && !moreBtn.contains(e.target)) closeExplorerMenu();
    });
    if (byId('explorerMenuAddToMod')) byId('explorerMenuAddToMod').addEventListener('click', function () { closeExplorerMenu(); modals.openAddToModModal(); });
    byId('explorerMenuNewFile').addEventListener('click', function () { closeExplorerMenu(); promptNewFile(); });
    byId('explorerMenuImport').addEventListener('click', function () { closeExplorerMenu(); modals.openImportAssetModal(); });
    byId('explorerMenuBakeIcon').addEventListener('click', function () { closeExplorerMenu(); post({ cmd: 'bakeIcon', targetName: state.openRelPath }); });
    if (byId('explorerMenuCollapse')) byId('explorerMenuCollapse').addEventListener('click', function () {
      closeExplorerMenu();
      if (state.leftTab === 'assets') {
        state.expandedUnits = {};
        renderAssetsTree();
      } else {
        state.expandedFolders = {};
        renderProjectTree();
      }
    });

    /* Unit-Slice Member Bar controls */
    if (byId('unitMemberSelect')) {
      byId('unitMemberSelect').addEventListener('change', function () {
        var cur = getActiveTab();
        if (cur && cur.kind === 'unit' && this.value) {
          if (state.activeSubTab === 'closure') switchSubTab('code');
          switchUnitTabMember(cur, this.value);
        }
      });
    }
    if (byId('btnToggleUnitClosure')) {
      byId('btnToggleUnitClosure').addEventListener('click', function () {
        var cur = getActiveTab();
        if (!cur || cur.kind !== 'unit') return;
        switchSubTab(state.activeSubTab === 'closure' ? 'code' : 'closure');
      });
    }
    if (byId('btnPopOutMemberTab')) {
      byId('btnPopOutMemberTab').addEventListener('click', function () {
        var cur = getActiveTab();
        if (cur && cur.kind === 'unit' && cur.relPath) {
          openProjectFile(cur.relPath, true);
        }
      });
    }

    /* Right dock header: breadcrumbs + undo/redo */
    byId('editorBreadcrumb').addEventListener('click', function (e) {
      var cb = e.target && e.target.closest ? e.target.closest('[data-crumb]') : null;
      if (cb) onBreadcrumbClick(parseInt(cb.getAttribute('data-crumb'), 10));
    });
    byId('btnEditorUndo').addEventListener('click', function () { handleShortcutName('Ctrl+Z'); });
    byId('btnEditorRedo').addEventListener('click', function () { handleShortcutName('Ctrl+Y'); });
    if (byId('btnSplitCodeRight')) byId('btnSplitCodeRight').addEventListener('click', toggleSecondaryCodePane);

    /* Side-by-Side Secondary Code Editor controls & draggable inner splitter */
    if (byId('secondaryCodeTargetSelect')) {
      byId('secondaryCodeTargetSelect').addEventListener('change', function () {
        loadSecondaryCodeTarget(this.value);
      });
    }
    if (byId('btnSaveSecondaryFile')) {
      byId('btnSaveSecondaryFile').addEventListener('click', saveSecondaryCodeFile);
    }
    if (byId('btnCloseSecondaryCode')) {
      byId('btnCloseSecondaryCode').addEventListener('click', function () { setSecondaryCodeOpen(false); });
    }
    var secTa = byId('secondaryCodeTextarea');
    if (secTa) {
      secTa.addEventListener('scroll', syncSecondaryCodeScroll, { passive: true });
      secTa.addEventListener('input', function () {
        if (!state.secondaryCode.editable) return;
        var v = secTa.value.indexOf('\r') !== -1 ? secTa.value.replace(/\r\n/g, '\n').replace(/\r/g, '\n') : secTa.value;
        state.secondaryCode.content = v;
        state.secondaryCode.dirty = (v !== state.secondaryCode.savedContent);
        renderSecondaryCodeBuffer(v, state.secondaryCode.relPath, state.secondaryCode.category, true, '');
      });
    }
    var spCodeInner = byId('splitCodeInner');
    if (spCodeInner) {
      var codeDrag = null;
      spCodeInner.addEventListener('pointerdown', function (e) {
        if (e.button !== 0) return;
        e.preventDefault();
        var pc = byId('paneCode');
        var rc = pc ? pc.getBoundingClientRect() : null;
        if (!rc || rc.width < 200) return;
        codeDrag = { pid: e.pointerId, startX: e.clientX, startPct: state.secondaryCode.widthPct, totalW: rc.width };
        spCodeInner.classList.add('dragging');
        byId('ideRoot').classList.add('df-resizing', 'df-resizing-col');
        try { spCodeInner.setPointerCapture(e.pointerId); } catch (err) {}
      });
      spCodeInner.addEventListener('pointermove', function (e) {
        if (!codeDrag) return;
        var dx = e.clientX - codeDrag.startX;
        var nextPct = Math.max(22, Math.min(78, codeDrag.startPct - (dx / codeDrag.totalW) * 100));
        state.secondaryCode.widthPct = nextPct;
        var pc = byId('paneCode');
        if (pc) pc.style.setProperty('--df-sec-code-w', nextPct.toFixed(1) + '%');
        if (codeIntel) codeIntel.refresh();
      });
      var endCodeDrag = function () {
        if (!codeDrag) return;
        spCodeInner.classList.remove('dragging');
        try { spCodeInner.releasePointerCapture(codeDrag.pid); } catch (err) {}
        byId('ideRoot').classList.remove('df-resizing', 'df-resizing-col');
        codeDrag = null;
      };
      spCodeInner.addEventListener('pointerup', endCodeDrag);
      spCodeInner.addEventListener('pointercancel', endCodeDrag);
      spCodeInner.addEventListener('lostpointercapture', endCodeDrag);
      spCodeInner.addEventListener('dblclick', function () {
        state.secondaryCode.widthPct = 50;
        var pc = byId('paneCode');
        if (pc) pc.style.setProperty('--df-sec-code-w', '50%');
        if (codeIntel) codeIntel.refresh();
      });
    }

    /* Mod-Wide Search & Replace Dock (#problemsSearchPane) */
    if (byId('modSearchCase')) {
      byId('modSearchCase').addEventListener('click', function () {
        state.modSearch.caseSens = !state.modSearch.caseSens;
        this.classList.toggle('active', state.modSearch.caseSens);
        this.setAttribute('aria-pressed', state.modSearch.caseSens ? 'true' : 'false');
      });
    }
    if (byId('modSearchWord')) {
      byId('modSearchWord').addEventListener('click', function () {
        state.modSearch.wholeWord = !state.modSearch.wholeWord;
        this.classList.toggle('active', state.modSearch.wholeWord);
        this.setAttribute('aria-pressed', state.modSearch.wholeWord ? 'true' : 'false');
      });
    }
    if (byId('modSearchRegex')) {
      byId('modSearchRegex').addEventListener('click', function () {
        state.modSearch.regex = !state.modSearch.regex;
        this.classList.toggle('active', state.modSearch.regex);
        this.setAttribute('aria-pressed', state.modSearch.regex ? 'true' : 'false');
      });
    }
    if (byId('modSearchInput')) {
      byId('modSearchInput').addEventListener('keydown', function (e) {
        if (e.key === 'Enter') { e.preventDefault(); runModWideSearch(false); }
        else if (e.key === 'Escape') { e.preventDefault(); setProblemsExpanded(false); }
      });
    }
    if (byId('modReplaceInput')) {
      byId('modReplaceInput').addEventListener('keydown', function (e) {
        if (e.key === 'Enter') { e.preventDefault(); runModWideSearch(true); }
      });
    }
    if (byId('modSearchGlob')) {
      byId('modSearchGlob').addEventListener('keydown', function (e) {
        if (e.key === 'Enter') { e.preventDefault(); runModWideSearch(false); }
      });
    }
    if (byId('btnModSearchRun')) byId('btnModSearchRun').addEventListener('click', function () { runModWideSearch(false); });
    if (byId('btnModReplaceAll')) byId('btnModReplaceAll').addEventListener('click', function () { runModWideSearch(true); });
    if (byId('modSearchResults')) {
      byId('modSearchResults').addEventListener('click', function (e) {
        var row = e.target && e.target.closest ? e.target.closest('[data-search-file]') : null;
        if (!row) return;
        var f = row.getAttribute('data-search-file');
        var ln = parseInt(row.getAttribute('data-search-line') || '1', 10);
        var cl = parseInt(row.getAttribute('data-search-col') || '1', 10);
        if (f) selectCodeLines(f, ln, ln, cl);
      });
    }

    /* Property grid filter + modified-only */
    byId('propFilterInput').addEventListener('input', function () {
      state.propFilter = (this.value || '').trim();
      renderPropertyGridNow();
    });
    byId('propModifiedOnly').addEventListener('change', function () {
      state.propModifiedOnly = !!this.checked;
      renderPropertyGridNow();
    });

    /* Bottom dock tabs, clear output */
    byId('problemsBarHead').addEventListener('click', function (e) {
      var t = e.target && e.target.closest ? e.target.closest('[data-dock-tab]') : null;
      if (t) setDockTab(t.getAttribute('data-dock-tab'));
    });
    byId('btnClearOutput').addEventListener('click', function () { byId('buildOutputLog').innerHTML = ''; });
    byId('menuViewResetCam').addEventListener('click', function () { closeMenus(); viewport.resetCamera(); });
    byId('menuViewTurntable').addEventListener('click', function () { closeMenus(); viewport.toggleTurntable(); });
    byId('menuViewTheme').addEventListener('click', function () {
      closeMenus();
      applyThemeUi(state.theme === 'dark' ? 'light' : 'dark', true);
    });

    /* Settings button */
    byId('menuSettingsBtn').addEventListener('click', function () {
      closeMenus();
      modals.openSettingsModal('appearance');
    });

    /* Right-pane sub-tabs: Visual | Logic | Timeline | Code | Properties */
    byId('editorSubtabsBar').addEventListener('click', function (e) {
      var tab = e.target && e.target.closest ? e.target.closest('[data-subtab]') : null;
      if (tab) switchSubTab(tab.getAttribute('data-subtab'));
    });

    /* Materials & FX inline mode segmented control */
    byId('btnMatFxMaterial').addEventListener('click', function () {
      state.matFxMode = 'material';
      var act = getActiveTab();
      if (act) act.matFxMode = 'material';
      mountActiveWorkbench();
    });
    byId('btnMatFxParticles').addEventListener('click', function () {
      state.matFxMode = 'fx';
      var act = getActiveTab();
      if (act) act.matFxMode = 'fx';
      mountActiveWorkbench();
    });

    /* Left sidebar tabs (Assets | Files) + Add to Mod + Filter */
    if (byId('tabLeftAssets')) byId('tabLeftAssets').addEventListener('click', function () { setLeftTab('assets'); });
    byId('tabLeftProject').addEventListener('click', function () { setLeftTab('project'); });

    byId('btnNewFile').addEventListener('click', function () {
      if (state.modDir) modals.openAddToModModal();
      else modals.openNewModModal();
    });

    byId('leftSearchInput').addEventListener('input', function () {
      state.searchFilter = (this.value || '').trim();
      if (state.leftTab === 'assets') renderAssetsTree();
      else renderProjectTree();
    });

    /* Code editor is managed by window.DoomforgeCodeIntel (ide_code_intel.js) */
    byId('btnSaveFile').addEventListener('click', saveOpenFile);

    /* Properties custom key-path disclosure setter */
    byId('btnApplyCstKey').addEventListener('click', function () {
      var k = (byId('cstKeyInput').value || '').trim();
      var v = byId('cstValInput').value || '';
      if (!k || !state.openRelPath) return;
      post({ cmd: 'cstSetKey', relPath: state.openRelPath, keyPath: k, value: v });
    });

    /* Collapsible Problems bar/drawer toggle, filter dropdown, Fix & Fix All */
    byId('btnToggleProblems').addEventListener('click', function () {
      setProblemsExpanded(!state.problemsExpanded);
    });
    byId('problemFilterSelect').addEventListener('change', function () {
      state.problemFilter = this.value || 'all';
      renderProblemsList();
    });
    byId('btnFixAll').addEventListener('click', function () {
      post({ cmd: 'applyQuickFix', fixAll: true });
    });
    byId('problemsList').addEventListener('click', function (e) {
      var ciFixBtn = e.target && e.target.closest ? e.target.closest('.btn-ci-quick-fix') : null;
      if (ciFixBtn) {
        var ciIdx = parseInt(ciFixBtn.getAttribute('data-ci-fix-idx'), 10);
        var vis = state._visibleProblems || [];
        if (codeIntel && vis[ciIdx] && vis[ciIdx]._liveCiDiag) {
          codeIntel.applyDiagnosticFix(vis[ciIdx]._liveCiDiag);
        }
        return;
      }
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
          selectCodeLines(f, ln, ln);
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

    /* Global IDE keyboard shortcuts (VS Code conventions) */
    document.addEventListener('keydown', function (e) {
      var ctrl = e.ctrlKey || e.metaKey;
      var key = (e.key || '').toLowerCase();
      if (ctrl && !e.altKey && !e.shiftKey && (key === 'k' || key === 'p')) {
        e.preventDefault();
        handleShortcutName('Ctrl+K');
        return;
      }
      if (palette.isOpen()) return;
      if (e.key === 'Escape' && state.openMenuId) {
        e.preventDefault();
        closeMenus();
        return;
      }
      var inDialog = modals.dialogs && modals.dialogs.count() > 0;
      if (inDialog) return;

      if (ctrl && !e.altKey && !e.shiftKey && key === 's') {
        e.preventDefault();
        if (document.activeElement === byId('secondaryCodeTextarea')) saveSecondaryCodeFile();
        else saveOpenFile();
      } else if (ctrl && !e.altKey && !e.shiftKey && e.key === '\\') {
        e.preventDefault();
        toggleSecondaryCodePane();
      } else if (ctrl && e.shiftKey && !e.altKey && key === 'f') {
        e.preventDefault();
        openModSearchDock();
      } else if (ctrl && e.shiftKey && !e.altKey && key === 'o') {
        e.preventDefault();
        openPalette('@');
      } else if (ctrl && !e.shiftKey && !e.altKey && key === 'g') {
        e.preventDefault();
        openPalette(':');
      } else if (ctrl && !e.altKey && !e.shiftKey && key === 'n') {
        e.preventDefault();
        modals.openAddToModModal();
      } else if (ctrl && !e.altKey && !e.shiftKey && key === 'w') {
        e.preventDefault();
        if (state.activeTabId) closeTab(state.activeTabId);
      } else if (ctrl && e.shiftKey && !e.altKey && key === 'p') {
        e.preventDefault();
        requestCompilePreview();
      } else if (ctrl && e.shiftKey && !e.altKey && key === 'b') {
        e.preventDefault();
        runVerify();
      } else if (ctrl && !e.shiftKey && !e.altKey && key === 'b') {
        e.preventDefault();
        layout.toggleExplorer();
      } else if (ctrl && !e.shiftKey && !e.altKey && key === 'j') {
        e.preventDefault();
        toggleBottomDock();
      } else if (!ctrl && e.altKey && !e.shiftKey && (e.key === '1' || e.key === '2' || e.key === '3')) {
        e.preventDefault();
        setTabViewMode(e.key === '1' ? 'visual' : (e.key === '2' ? 'split' : 'code'));
      } else if (!ctrl && !e.altKey && e.key === 'F5') {
        e.preventDefault();
        openSandboxTab(false);
      } else if (ctrl && e.shiftKey && !e.altKey && key === 's') {
        e.preventDefault();
        modals.openSaveModAsModal();
      } else if (ctrl && !e.altKey && key === 'z' && !e.shiftKey) {
        if (typeof pageKeys !== 'undefined' && pageKeys.belongsToControl(e.target)) return;
        e.preventDefault();
        handleShortcutName('Ctrl+Z');
      } else if (ctrl && !e.altKey && (key === 'y' || (key === 'z' && e.shiftKey))) {
        if (typeof pageKeys !== 'undefined' && pageKeys.belongsToControl(e.target)) return;
        e.preventDefault();
        handleShortcutName('Ctrl+Y');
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
