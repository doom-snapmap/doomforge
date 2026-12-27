/* ide_modals.js -- Focused Studio modals for Doomforge (New Mod, Open Mod,
 * Import Asset, Budget & Engine Pools, DCC Integrations, Settings left-rail modal,
 * and New File prompt).
 * Respects product boundaries: Workshop publishing and Ed25519 publishing keys live
 * exclusively in Snapmap+ Studio's in-game Mods tab.
 * Reuses /shared/page_keys.js for focus trapping and Escape stack. Pure 7-bit ASCII.
 */
var DfIdeModals = (function () {
  'use strict';

  var SETTINGS_META = {
    appearance: {
      title: 'Appearance',
      sub: 'Configure Studio theme and workspace layout behavior.'
    },
    paths: {
      title: 'Game Paths',
      sub: 'Detected local Steam game directories for clean-room asset importing.'
    },
    verification: {
      title: 'Verification',
      sub: 'Default budget limits and 2-player co-op script simulation options.'
    },
    rendering: {
      title: 'Rendering',
      sub: '3D viewport rasterizer and lightmap denoiser status.'
    }
  };

  /* Retail Profile 0 (Vanilla 100%) vs Profile 1 (Snapmap+ PC Expanded) limits */
  var BUDGET_PROFILES = {
    vanilla: {
      label: 'Vanilla 100%',
      scale: 1.0,
      limits: {
        network: 672,
        entities: 14284,
        renderModels: 10384,
        lights: 2038,
        decals: 8192,
        numAI: 64,
        editorModels: 768,
        thinks: 1000,
        worldAreas: 8192,
        generalKB: 500000,
        renderKB: 0,
        collisionKB: 0
      }
    },
    expanded: {
      label: 'Snapmap+ PC Expanded',
      scale: 0.45,
      limits: {
        network: 2048,
        entities: 14800,
        renderModels: 13800,
        lights: 3200,
        decals: 16384,
        numAI: 256,
        editorModels: 1536,
        thinks: 2000,
        worldAreas: 8192,
        generalKB: 2500000,
        renderKB: 0,
        collisionKB: 0
      }
    }
  };

  function escHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function fmtInt(n) {
    var v = Math.max(0, Math.round(Number(n) || 0));
    return String(v).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  }

  function create(env) {
    var byId = env.byId;
    var post = env.post;
    var toast = env.toast;
    var onThemeSelect = env.onThemeSelect || function () {};
    var onPreferencesChange = env.onPreferencesChange || function () {};

    var dialogs = (typeof pageKeys !== 'undefined' && pageKeys.createDialogs)
      ? pageKeys.createDialogs(document)
      : null;

    if (dialogs) {
      document.addEventListener('keydown', function (e) { dialogs.onKeyDown(e); });
    }

    function openOverlay(el, onEscape, focusEl) {
      if (!el) return;
      if (!el._dfBackdropBound) {
        el._dfBackdropBound = true;
        el.addEventListener('mousedown', function (e) {
          if (e.target === el && typeof el._dfOnBackdrop === 'function') {
            el._dfOnBackdrop();
          }
        });
      }
      el._dfOnBackdrop = onEscape || function () { closeOverlay(el); };
      if (dialogs) dialogs.open(el, { onEscape: onEscape, focus: focusEl });
      else {
        el.style.display = 'flex';
        el.setAttribute('aria-hidden', 'false');
      }
    }

    function closeOverlay(el) {
      if (!el) return;
      if (dialogs) dialogs.close(el);
      else {
        el.style.display = 'none';
        el.setAttribute('aria-hidden', 'true');
      }
    }

    var modalState = {
      templates: [],
      installedMods: [],
      activeModDir: '',
      modsRoot: '',
      detectedInstalls: {},
      budgetProfile: 'vanilla',
      coopSimEnabled: true,
      autoExpandProblems: true,
      lastVerify: null
    };

    /* ---------------------------------------------------------------------
     * 1. New Mod Modal (7 Starter Templates)
     * --------------------------------------------------------------------- */
    function setTemplates(list) {
      modalState.templates = Array.isArray(list) ? list : [];
      var sel = byId('nmTemplate');
      if (!sel) return;
      sel.innerHTML = '';
      for (var i = 0; i < modalState.templates.length; i++) {
        var t = modalState.templates[i];
        var opt = document.createElement('option');
        opt.value = t.name;
        opt.textContent = t.title || t.name;
        sel.appendChild(opt);
      }
      syncTemplateDesc();
    }

    function syncTemplateDesc() {
      var sel = byId('nmTemplate');
      var desc = byId('nmTemplateDesc');
      if (!sel || !desc) return;
      var val = sel.value;
      for (var i = 0; i < modalState.templates.length; i++) {
        if (modalState.templates[i].name === val) {
          desc.textContent = modalState.templates[i].summary || '';
          return;
        }
      }
      desc.textContent = '';
    }

    function openNewModModal() {
      var st = byId('nmStatus');
      if (st) { st.textContent = ''; st.className = 'st-modal-status'; }
      openOverlay(byId('newModModal'), closeNewModModal, byId('nmTemplate'));
    }

    function closeNewModModal() {
      closeOverlay(byId('newModModal'));
    }

    /* ---------------------------------------------------------------------
     * 2. Open Mod Modal (Installed Mods .st-list + Custom Path)
     * --------------------------------------------------------------------- */
    function setInstalledMods(list, activeDir, modsRoot) {
      if (Array.isArray(list)) modalState.installedMods = list;
      if (typeof activeDir === 'string') modalState.activeModDir = activeDir;
      if (typeof modsRoot === 'string' && modsRoot) {
        modalState.modsRoot = modsRoot;
        var mr = byId('setModsRootMeta');
        if (mr) mr.textContent = modsRoot;
      }
      renderInstalledModsList();
    }

    function renderInstalledModsList() {
      var host = byId('openModList');
      var note = byId('openModCountNote');
      var list = modalState.installedMods || [];
      if (note) note.textContent = list.length + (list.length === 1 ? ' mod' : ' mods');
      if (!host) return;

      if (!list.length) {
        host.innerHTML = '<div class="st-list-row"><span class="st-note">No local mods found in your Snapmap+ mods folder yet.</span></div>';
        return;
      }

      host.innerHTML = '';
      var activeLow = (modalState.activeModDir || '').toLowerCase();
      for (var i = 0; i < list.length; i++) {
        (function (mod) {
          var isCurrent = activeLow && String(mod.dir || '').toLowerCase() === activeLow;
          var row = document.createElement('div');
          row.className = 'st-list-row df-mod-row' + (isCurrent ? ' active' : '');
          row.setAttribute('role', 'button');
          row.setAttribute('tabindex', '0');
          row.innerHTML =
            '<div class="df-mod-row-main">' +
              '<div class="df-mod-row-title">' + escHtml(mod.name || mod.folder || 'Untitled Mod') + '</div>' +
              '<div class="df-mod-row-sub">' + escHtml(mod.folder || mod.dir || '') + '</div>' +
            '</div>' +
            '<span class="st-note">' + (isCurrent ? 'Open' : 'Select') + '</span>';
          var pick = function () {
            post({ cmd: 'openProject', modDir: mod.dir });
            closeOpenModModal();
          };
          row.addEventListener('click', pick);
          row.addEventListener('keydown', function (e) {
            if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(); }
          });
          host.appendChild(row);
        })(list[i]);
      }
    }

    function openOpenModModal() {
      var inp = byId('openModPathInput');
      if (inp) inp.value = modalState.activeModDir || '';
      var st = byId('openModStatus');
      if (st) { st.textContent = ''; st.className = 'st-modal-status'; }
      post({ cmd: 'listInstalledMods' });
      renderInstalledModsList();
      openOverlay(byId('openModModal'), closeOpenModModal, inp);
    }

    function closeOpenModModal() {
      closeOverlay(byId('openModModal'));
    }

    function openSaveModAsModal() {
      var inp = byId('saveAsPathInput');
      var st = byId('saveModAsStatus');
      var clean = byId('saveAsCleanCheck');
      var sw = byId('saveAsSwitchCheck');
      if (inp) inp.value = modalState.activeModDir ? (modalState.activeModDir + '-copy') : '';
      if (clean) clean.checked = false;
      if (sw) sw.checked = false;
      if (st) { st.textContent = ''; st.className = 'st-modal-status'; }
      openOverlay(byId('saveModAsModal'), closeSaveModAsModal, inp);
    }

    function closeSaveModAsModal() {
      closeOverlay(byId('saveModAsModal'));
    }

    /* ---------------------------------------------------------------------
     * 3. Import Asset Modal (DCC Files + 5 Clean-Room Game Importers)
     * --------------------------------------------------------------------- */
    function syncImportSourceUi() {
      var kind = (byId('impGameKind') || {}).value || 'dcc';
      var isDcc = (kind === 'dcc');
      var rootGrp = byId('impRootGroup');
      var archSec = byId('impArchiveBrowserSection');
      var specLbl = byId('impAssetSpecLabel');
      var specInp = byId('impAssetSpec');
      var note = byId('impDetectNote');
      var rootInp = byId('impSourceRoot');

      if (rootGrp) rootGrp.hidden = isDcc;
      if (archSec) archSec.hidden = isDcc;

      if (isDcc) {
        if (specLbl) specLbl.textContent = 'Source File Path on Disk';
        if (specInp) specInp.placeholder = 'C:\\path\\to\\model.glb';
        if (note) note.textContent = 'Copies the file non-destructively into .studio/sources/ inside the active mod.';
      } else {
        var detectedPath = modalState.detectedInstalls[kind] || '';
        if (rootInp && !rootInp.dataset.userEdited) {
          rootInp.value = detectedPath;
        }
        if (specLbl) specLbl.textContent = 'Archive Asset Identifier or Path';
        if (specInp) specInp.placeholder = 'e.g. imp, plasma_rifle, or selected archive entry';
        if (note) {
          note.textContent = detectedPath
            ? ('Detected local install: ' + detectedPath)
            : 'Local install not auto-detected -- enter the game or archive folder path above.';
        }
      }
    }

    function openImportAssetModal() {
      var st = byId('impModalStatus');
      if (st) { st.textContent = ''; st.className = 'st-modal-status'; }
      var rootInp = byId('impSourceRoot');
      if (rootInp) delete rootInp.dataset.userEdited;
      syncImportSourceUi();
      post({ cmd: 'importerAction', op: 'detect' });
      openOverlay(byId('importAssetModal'), closeImportAssetModal, byId('impGameKind'));
    }

    function closeImportAssetModal() {
      closeOverlay(byId('importAssetModal'));
    }

    function onImporterResult(msg) {
      if (!msg) return;
      if (msg.op === 'detect' && msg.installs) {
        modalState.detectedInstalls = msg.installs;
        syncImportSourceUi();
        syncSettingsDetectedPaths();
        return;
      }

      var st = byId('impModalStatus');
      if (msg.op === 'list') {
        var host = byId('impAssetList');
        var cntNote = byId('impResultCountNote');
        var items = (msg.data && Array.isArray(msg.data.items)) ? msg.data.items : [];
        if (cntNote) cntNote.textContent = items.length + ' matches';
        if (!host) return;
        if (!msg.ok || !items.length) {
          host.innerHTML = '<div class="st-list-row"><span class="st-note">' +
            escHtml(msg.error || 'No matching assets found in archive.') + '</span></div>';
          return;
        }
        host.innerHTML = '';
        var cap = Math.min(items.length, 120);
        for (var i = 0; i < cap; i++) {
          (function (it) {
            var idStr = typeof it === 'string' ? it : (it.id || it.name || it.path || '');
            var kindStr = (it && it.kind) ? it.kind : '';
            var row = document.createElement('div');
            row.className = 'st-list-row df-mod-row';
            row.innerHTML =
              '<div class="df-mod-row-main">' +
                '<div class="df-mod-row-sub">' + escHtml(idStr) + '</div>' +
              '</div>' +
              (kindStr ? '<span class="st-note">' + escHtml(kindStr) + '</span>' : '');
            row.addEventListener('click', function () {
              var specInp = byId('impAssetSpec');
              if (specInp) specInp.value = idStr;
            });
            host.appendChild(row);
          })(items[i]);
        }
        return;
      }

      /* Import result */
      if (msg.ok) {
        if (st) {
          st.textContent = 'Imported ' + (msg.filesWritten || 1) + ' file(s)' +
            (msg.primaryDecl ? (' -> ' + msg.primaryDecl) : '');
          st.className = 'st-modal-status ok';
        }
        toast('Imported asset into active mod.', 'ok');
        closeImportAssetModal();
      } else {
        if (st) {
          st.textContent = msg.error || 'Import failed.';
          st.className = 'st-modal-status err';
        }
      }
    }

    /* ---------------------------------------------------------------------
     * 4. Budget & Engine Pools Modal (Vanilla 100% vs Snapmap+ PC Expanded)
     * --------------------------------------------------------------------- */
    function setLastVerify(verifyMsg) {
      modalState.lastVerify = verifyMsg || null;
      renderBudgetModal();
    }

    function setBudgetProfile(profName) {
      modalState.budgetProfile = (profName === 'expanded') ? 'expanded' : 'vanilla';
      var bSel = byId('budgetProfileSelect');
      if (bSel && bSel.value !== modalState.budgetProfile) bSel.value = modalState.budgetProfile;
      var sSel = byId('setBudgetProfileSelect');
      if (sSel && sSel.value !== modalState.budgetProfile) sSel.value = modalState.budgetProfile;
      renderBudgetModal();
      onPreferencesChange(getPreferences());
    }

    function renderBudgetModal() {
      var metersHost = byId('budgetModalMeters');
      var tbody = byId('budgetPoolsTbody');
      var note = byId('budgetModalNote');
      if (!metersHost || !tbody) return;

      var prof = BUDGET_PROFILES[modalState.budgetProfile] || BUDGET_PROFILES.vanilla;
      var b = (modalState.lastVerify && modalState.lastVerify.budget) || {};
      var build = (modalState.lastVerify && modalState.lastVerify.build) || {};

      /* Scale vanilla-normalized percentages when viewing Snapmap+ PC Expanded */
      var netRatio = BUDGET_PROFILES.vanilla.limits.network / prof.limits.network;
      var objRatio = BUDGET_PROFILES.vanilla.limits.entities / prof.limits.entities;
      var memRatio = BUDGET_PROFILES.vanilla.limits.renderModels / prof.limits.renderModels;
      var demRatio = BUDGET_PROFILES.vanilla.limits.numAI / prof.limits.numAI;
      var decRatio = BUDGET_PROFILES.vanilla.limits.decals / prof.limits.decals;

      var meters = [
        { label: 'Network', pct: (Number(b.networkPct) || 0) * netRatio },
        { label: 'Objects', pct: (Number(b.objectsPct) || 0) * objRatio },
        { label: 'Memory',  pct: (Number(b.memoryPct)  || 0) * memRatio },
        { label: 'Demons',  pct: (Number(b.demonsPct)  || 0) * demRatio },
        { label: 'Decals',  pct: (Number(b.decalsPct)  || 0) * decRatio }
      ];

      metersHost.innerHTML = meters.map(function (m) {
        var v = Math.max(0, m.pct);
        var cls = 'pcl-bar' + (v >= 100.0 ? ' pcl-over' : (v >= 75.0 ? ' pcl-warn' : ''));
        return '<div class="df-budget-meter-item">' +
          '<div class="df-budget-meter-head"><span>' + escHtml(m.label) + '</span><strong>' + v.toFixed(1) + '%</strong></div>' +
          '<div class="' + cls + '"><i style="width:' + Math.min(100.0, v).toFixed(1) + '%"></i></div>' +
        '</div>';
      }).join('');

      if (note) {
        note.textContent = modalState.lastVerify
          ? ('Profile: ' + prof.label)
          : 'Run Verify to measure live mod resource usage.';
      }

      var usedModels = Number(b.renderModels) || 0;
      var usedLights = Number(b.dynamicLights) || 0;
      var usedShadows = Number(b.shadowAtlasSlices) || 0;
      var usedNet = Math.round(((Number(b.networkPct) || 0) / 100.0) * BUDGET_PROFILES.vanilla.limits.network);
      var usedEnts = Math.round(((Number(b.objectsPct) || 0) / 100.0) * 64);
      var usedAi = Math.round(((Number(b.demonsPct) || 0) / 100.0) * BUDGET_PROFILES.vanilla.limits.numAI);
      var usedDecals = Math.round(((Number(b.decalsPct) || 0) / 100.0) * BUDGET_PROFILES.vanilla.limits.decals);
      var totalKb = Math.round((Number(build.totalSize) || 0) / 1024);

      var rows = [
        ['Entities Pool',         fmtInt(usedEnts),    fmtInt(prof.limits.entities),     '16,382 hard engine cap'],
        ['Render Models Pool',    fmtInt(usedModels),  fmtInt(prof.limits.renderModels), '16,384 hard engine cap'],
        ['Dynamic Render Lights', fmtInt(usedLights),  fmtInt(prof.limits.lights),       '4,096 hard engine cap'],
        ['Shadow Atlas Slices',   fmtInt(usedShadows), '256 room target',                '819 OpenGL / 1,024 Vulkan'],
        ['Network Replicated',    fmtInt(usedNet),     fmtInt(prof.limits.network),      '2,048 wire pool'],
        ['Active AI Demons',      fmtInt(usedAi),      fmtInt(prof.limits.numAI),        '256 active AI pool'],
        ['Decals',                fmtInt(usedDecals),  fmtInt(prof.limits.decals),       '16,384 decal pool'],
        ['Editor Models',         fmtInt(usedModels),  fmtInt(prof.limits.editorModels), '2,048 Toybox palette'],
        ['Active Thinks',         fmtInt(usedEnts),    fmtInt(prof.limits.thinks),       '4,096 think list'],
        ['World Areas',           '1',                 fmtInt(prof.limits.worldAreas),   '8,192 portal areas'],
        ['General Memory (KB)',   fmtInt(totalKb),     fmtInt(prof.limits.generalKB),    'Physical RAM / VRAM'],
        ['Render & Collision KB', fmtInt(totalKb),     'Un-swapped accounting',          'Physical geometry heap']
      ];

      tbody.innerHTML = rows.map(function (r) {
        return '<tr>' +
          '<td>' + escHtml(r[0]) + '</td>' +
          '<td class="mono">' + escHtml(r[1]) + '</td>' +
          '<td class="mono">' + escHtml(r[2]) + '</td>' +
          '<td class="muted">' + escHtml(r[3]) + '</td>' +
        '</tr>';
      }).join('');
    }

    function openBudgetModal() {
      renderBudgetModal();
      if (!modalState.lastVerify && modalState.activeModDir) {
        post({ cmd: 'runVerify', checkCoop: modalState.coopSimEnabled });
      }
      openOverlay(byId('budgetModal'), closeBudgetModal, byId('budgetProfileSelect'));
    }

    function closeBudgetModal() {
      closeOverlay(byId('budgetModal'));
    }

    /* ---------------------------------------------------------------------
     * 5. DCC Integrations Modal
     * --------------------------------------------------------------------- */
    function openDccModal() {
      openOverlay(byId('dccModal'), closeDccModal, byId('btnDoneDcc'));
    }

    function closeDccModal() {
      closeOverlay(byId('dccModal'));
    }

    /* ---------------------------------------------------------------------
     * 6. Settings Left-Rail Modal (Appearance, Game Paths, Verification, Rendering)
     * --------------------------------------------------------------------- */
    function switchSettingsCategory(catId) {
      var key = SETTINGS_META[catId] ? catId : 'appearance';
      var navs = document.querySelectorAll('#settingsModal [data-settings-section]');
      for (var i = 0; i < navs.length; i++) {
        var on = navs[i].getAttribute('data-settings-section') === key;
        navs[i].classList.toggle('active', on);
        navs[i].setAttribute('aria-selected', on ? 'true' : 'false');
      }
      var panes = document.querySelectorAll('#settingsModal [data-settings-pane]');
      for (var j = 0; j < panes.length; j++) {
        panes[j].hidden = (panes[j].getAttribute('data-settings-pane') !== key);
      }
      var meta = SETTINGS_META[key];
      if (byId('settingsSectionTitle')) byId('settingsSectionTitle').textContent = meta.title;
      if (byId('settingsSectionSub')) byId('settingsSectionSub').textContent = meta.sub;
    }

    function syncSettingsDetectedPaths() {
      var d = modalState.detectedInstalls || {};
      var map = [
        ['setPathStock2016', d.stock2016],
        ['setPathEternal',   d.eternal],
        ['setPathDarkAges',  d.darkages],
        ['setPathDoom3',     d.doom3],
        ['setPathCodWaw',    d.codwaw]
      ];
      for (var i = 0; i < map.length; i++) {
        var el = byId(map[i][0]);
        if (el) el.textContent = map[i][1] ? map[i][1] : 'Not detected on this PC';
      }
    }

    function syncHostInfo(info) {
      if (!info) return;
      if (info.modsRoot) {
        modalState.modsRoot = info.modsRoot;
        if (byId('setModsRootMeta')) byId('setModsRootMeta').textContent = info.modsRoot;
      }
      if (info.doomRoot && !modalState.detectedInstalls.stock2016) {
        modalState.detectedInstalls.stock2016 = info.doomRoot;
        syncSettingsDetectedPaths();
      }
      if (byId('setRenderAdapterMeta')) {
        var backend = info.usingWarp ? 'D3D11 WARP Software Rasterizer' : 'D3D11 Hardware GPU';
        if (info.adapterName) backend += ' (' + info.adapterName + ')';
        byId('setRenderAdapterMeta').textContent = backend;
      }
      if (info.theme && byId('setThemeSelect')) {
        byId('setThemeSelect').value = (info.theme === 'light') ? 'light' : 'dark';
      }
    }

    function openSettingsModal(initialCategory) {
      switchSettingsCategory(initialCategory || 'appearance');
      post({ cmd: 'importerAction', op: 'detect' });
      openOverlay(byId('settingsModal'), closeSettingsModal, byId('settingsNavAppearance'));
    }

    function closeSettingsModal() {
      closeOverlay(byId('settingsModal'));
    }

    function getPreferences() {
      return {
        budgetProfile: modalState.budgetProfile,
        coopSimEnabled: modalState.coopSimEnabled,
        autoExpandProblems: modalState.autoExpandProblems
      };
    }

    /* ---------------------------------------------------------------------
     * 7. Lightweight Path Prompt Modal (New File)
     * --------------------------------------------------------------------- */
    var promptCallback = null;
    function openPathPrompt(title, label, placeholder, initialVal, onConfirm) {
      var ov = byId('pathPromptModal');
      if (byId('pathPromptTitle')) byId('pathPromptTitle').textContent = title || 'Enter Path';
      if (byId('pathPromptLabel')) byId('pathPromptLabel').textContent = label || 'Path';
      var inp = byId('pathPromptInput');
      if (inp) {
        inp.placeholder = placeholder || '';
        inp.value = initialVal || '';
      }
      promptCallback = onConfirm || null;
      openOverlay(ov, closePathPrompt, inp);
    }

    function closePathPrompt() {
      promptCallback = null;
      closeOverlay(byId('pathPromptModal'));
    }

    /* ---------------------------------------------------------------------
     * Wire Modal Event Listeners
     * --------------------------------------------------------------------- */
    if (byId('nmTemplate')) byId('nmTemplate').addEventListener('change', syncTemplateDesc);
    if (byId('btnCloseNewMod')) byId('btnCloseNewMod').addEventListener('click', closeNewModModal);
    if (byId('btnCancelNewMod')) byId('btnCancelNewMod').addEventListener('click', closeNewModModal);
    if (byId('btnConfirmNewMod')) {
      byId('btnConfirmNewMod').addEventListener('click', function () {
        var title = ((byId('nmTitle') || {}).value || '').trim() || 'New Mod';
        var author = ((byId('nmAuthor') || {}).value || '').trim() || 'Creator';
        var salt = ((byId('nmSalt') || {}).value || '').trim();
        var dir = ((byId('nmDir') || {}).value || '').trim();
        var tpl = ((byId('nmTemplate') || {}).value || 'enemy');
        var st = byId('nmStatus');
        if (st) { st.textContent = 'Creating mod workspace...'; st.className = 'st-modal-status busy'; }
        post({
          cmd: 'createProject',
          title: title,
          author: author,
          modId: salt,
          modDir: dir,
          templateKind: tpl
        });
      });
    }

    if (byId('btnCloseOpenMod')) byId('btnCloseOpenMod').addEventListener('click', closeOpenModModal);
    if (byId('btnCancelOpenMod')) byId('btnCancelOpenMod').addEventListener('click', closeOpenModModal);
    if (byId('btnConfirmOpenMod')) {
      byId('btnConfirmOpenMod').addEventListener('click', function () {
        var dir = ((byId('openModPathInput') || {}).value || '').trim();
        if (!dir) return;
        post({ cmd: 'openProject', modDir: dir });
        closeOpenModModal();
      });
    }
    if (byId('openModPathInput')) {
      byId('openModPathInput').addEventListener('keydown', function (e) {
        if (e.key === 'Enter') { e.preventDefault(); byId('btnConfirmOpenMod').click(); }
      });
    }

    if (byId('btnCloseSaveModAs')) byId('btnCloseSaveModAs').addEventListener('click', closeSaveModAsModal);
    if (byId('btnCancelSaveModAs')) byId('btnCancelSaveModAs').addEventListener('click', closeSaveModAsModal);
    if (byId('btnSaveAsConfirm')) {
      byId('btnSaveAsConfirm').addEventListener('click', function () {
        var dir = ((byId('saveAsPathInput') || {}).value || '').trim();
        if (!dir) {
          var st = byId('saveModAsStatus');
          if (st) { st.textContent = 'Enter a destination folder path.'; st.className = 'st-modal-status err'; }
          return;
        }
        var clean = !!(byId('saveAsCleanCheck') && byId('saveAsCleanCheck').checked);
        var sw = !!(byId('saveAsSwitchCheck') && byId('saveAsSwitchCheck').checked);
        post({ cmd: 'saveModAs', dstDir: dir, clean: clean, switchWorkspace: sw && !clean });
        closeSaveModAsModal();
      });
    }
    if (byId('saveAsPathInput')) {
      byId('saveAsPathInput').addEventListener('keydown', function (e) {
        if (e.key === 'Enter') { e.preventDefault(); byId('btnSaveAsConfirm').click(); }
      });
    }

    if (byId('impGameKind')) {
      byId('impGameKind').addEventListener('change', function () {
        var rootInp = byId('impSourceRoot');
        if (rootInp) delete rootInp.dataset.userEdited;
        syncImportSourceUi();
      });
    }
    if (byId('impSourceRoot')) {
      byId('impSourceRoot').addEventListener('input', function () {
        this.dataset.userEdited = '1';
      });
    }
    if (byId('btnImpSearch')) {
      byId('btnImpSearch').addEventListener('click', function () {
        var kind = ((byId('impGameKind') || {}).value || 'stock2016');
        if (kind === 'dcc') return;
        var root = ((byId('impSourceRoot') || {}).value || '').trim();
        var q = ((byId('impSearchInput') || {}).value || '').trim();
        post({ cmd: 'importerAction', op: 'list', gameKind: kind, sourceRoot: root, assetSpec: q });
      });
    }
    if (byId('impSearchInput')) {
      byId('impSearchInput').addEventListener('keydown', function (e) {
        if (e.key === 'Enter') { e.preventDefault(); byId('btnImpSearch').click(); }
      });
    }
    if (byId('btnCloseImportAsset')) byId('btnCloseImportAsset').addEventListener('click', closeImportAssetModal);
    if (byId('btnCancelImportAsset')) byId('btnCancelImportAsset').addEventListener('click', closeImportAssetModal);
    if (byId('btnConfirmImportAsset')) {
      byId('btnConfirmImportAsset').addEventListener('click', function () {
        var kind = ((byId('impGameKind') || {}).value || 'dcc');
        var root = ((byId('impSourceRoot') || {}).value || '').trim();
        var spec = ((byId('impAssetSpec') || {}).value || '').trim();
        var asName = ((byId('impAsName') || {}).value || '').trim();
        var st = byId('impModalStatus');
        if (!spec) {
          if (st) { st.textContent = 'Enter a source file path or select an archive asset.'; st.className = 'st-modal-status err'; }
          return;
        }
        if (st) { st.textContent = 'Importing asset...'; st.className = 'st-modal-status busy'; }
        post({
          cmd: 'importerAction',
          op: kind === 'dcc' ? 'importDcc' : 'import',
          gameKind: kind,
          sourceRoot: root,
          assetSpec: spec,
          asName: asName
        });
      });
    }

    if (byId('budgetProfileSelect')) {
      byId('budgetProfileSelect').addEventListener('change', function () {
        setBudgetProfile(this.value);
      });
    }
    if (byId('btnRefreshBudget')) {
      byId('btnRefreshBudget').addEventListener('click', function () {
        post({ cmd: 'runVerify', checkCoop: modalState.coopSimEnabled });
      });
    }
    if (byId('btnCloseBudget')) byId('btnCloseBudget').addEventListener('click', closeBudgetModal);
    if (byId('btnDoneBudget')) byId('btnDoneBudget').addEventListener('click', closeBudgetModal);

    if (byId('btnCloseDcc')) byId('btnCloseDcc').addEventListener('click', closeDccModal);
    if (byId('btnDoneDcc')) byId('btnDoneDcc').addEventListener('click', closeDccModal);

    /* Settings modal navigation & live bindings */
    var sNavs = document.querySelectorAll('#settingsModal [data-settings-section]');
    for (var ni = 0; ni < sNavs.length; ni++) {
      sNavs[ni].addEventListener('click', function () {
        switchSettingsCategory(this.getAttribute('data-settings-section'));
      });
    }
    if (byId('settingsCloseBtn')) byId('settingsCloseBtn').addEventListener('click', closeSettingsModal);
    if (byId('settingsDoneBtn')) byId('settingsDoneBtn').addEventListener('click', closeSettingsModal);

    if (byId('setThemeSelect')) {
      byId('setThemeSelect').addEventListener('change', function () {
        onThemeSelect(this.value);
      });
    }
    if (byId('setAutoExpandProblems')) {
      byId('setAutoExpandProblems').addEventListener('change', function () {
        modalState.autoExpandProblems = !!this.checked;
        onPreferencesChange(getPreferences());
      });
    }
    if (byId('setBudgetProfileSelect')) {
      byId('setBudgetProfileSelect').addEventListener('change', function () {
        setBudgetProfile(this.value);
      });
    }
    if (byId('setCoopSimToggle')) {
      byId('setCoopSimToggle').addEventListener('change', function () {
        modalState.coopSimEnabled = !!this.checked;
        onPreferencesChange(getPreferences());
      });
    }
    if (byId('setDefaultPassSelect')) {
      byId('setDefaultPassSelect').addEventListener('change', function () {
        var passSel = byId('viewportPassSelect');
        if (passSel) {
          passSel.value = this.value;
          passSel.dispatchEvent(new Event('change'));
        }
      });
    }
    if (byId('btnSettingsDetectGames')) {
      byId('btnSettingsDetectGames').addEventListener('click', function () {
        post({ cmd: 'importerAction', op: 'detect' });
      });
    }

    if (byId('btnClosePathPrompt')) byId('btnClosePathPrompt').addEventListener('click', closePathPrompt);
    if (byId('btnCancelPathPrompt')) byId('btnCancelPathPrompt').addEventListener('click', closePathPrompt);
    if (byId('btnConfirmPathPrompt')) {
      byId('btnConfirmPathPrompt').addEventListener('click', function () {
        var val = ((byId('pathPromptInput') || {}).value || '').trim();
        var cb = promptCallback;
        closePathPrompt();
        if (cb && val) cb(val);
      });
    }
    if (byId('pathPromptInput')) {
      byId('pathPromptInput').addEventListener('keydown', function (e) {
        if (e.key === 'Enter') {
          e.preventDefault();
          byId('btnConfirmPathPrompt').click();
        }
      });
    }

    return {
      dialogs: dialogs,
      setTemplates: setTemplates,
      setInstalledMods: setInstalledMods,
      setLastVerify: setLastVerify,
      syncHostInfo: syncHostInfo,
      getPreferences: getPreferences,
      openNewModModal: openNewModModal,
      closeNewModModal: closeNewModModal,
      openOpenModModal: openOpenModModal,
      closeOpenModModal: closeOpenModModal,
      openSaveModAsModal: openSaveModAsModal,
      closeSaveModAsModal: closeSaveModAsModal,
      openImportAssetModal: openImportAssetModal,
      closeImportAssetModal: closeImportAssetModal,
      onImporterResult: onImporterResult,
      openBudgetModal: openBudgetModal,
      closeBudgetModal: closeBudgetModal,
      openDccModal: openDccModal,
      closeDccModal: closeDccModal,
      openSettingsModal: openSettingsModal,
      closeSettingsModal: closeSettingsModal,
      switchSettingsCategory: switchSettingsCategory,
      openPathPrompt: openPathPrompt,
      closePathPrompt: closePathPrompt
    };
  }

  return { create: create };
})();
