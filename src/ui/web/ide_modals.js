/* ide_modals.js -- Dialogs & Workshop Publishing integration for Doomforge Studio.
 * Reuses /shared/page_keys.js (focus trapping & Escape stack) and /shared/publishing_key.js.
 * Pure 7-bit ASCII.
 */
var DfIdeModals = (function () {
  'use strict';

  function create(env) {
    var byId = env.byId;
    var post = env.post;
    var toast = env.toast;
    var dialogs = (typeof pageKeys !== 'undefined' && pageKeys.createDialogs)
      ? pageKeys.createDialogs(document)
      : null;

    if (dialogs) {
      document.addEventListener('keydown', function (e) { dialogs.onKeyDown(e); });
    }

    function openOverlay(el, onEscape, focusEl) {
      if (!el) return;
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

    /* 1. Shared publishing_key.js instance */
    var pubKeyCtrl = null;
    if (typeof publishingKey !== 'undefined' && publishingKey.create) {
      pubKeyCtrl = publishingKey.create({
        byId: byId,
        post: post,
        toast: toast,
        dialogs: dialogs
      });
      pubKeyCtrl.bind();
    }

    /* 2. New Mod Wizard across all 7 Rule-46 starter templates */
    var templatesCatalog = [];
    function setTemplates(list) {
      templatesCatalog = Array.isArray(list) ? list : [];
      var sel = byId('nmTemplate');
      if (!sel) return;
      sel.innerHTML = '';
      for (var i = 0; i < templatesCatalog.length; i++) {
        var t = templatesCatalog[i];
        var opt = document.createElement('option');
        opt.value = t.name;
        opt.textContent = t.name + ' -- ' + (t.title || t.summary || '');
        sel.appendChild(opt);
      }
      syncTemplateDesc();
    }

    function syncTemplateDesc() {
      var sel = byId('nmTemplate');
      var desc = byId('nmTemplateDesc');
      if (!sel || !desc) return;
      var val = sel.value;
      for (var i = 0; i < templatesCatalog.length; i++) {
        if (templatesCatalog[i].name === val) {
          desc.textContent = templatesCatalog[i].summary || '';
          return;
        }
      }
      desc.textContent = '';
    }

    function openNewModModal() {
      var ov = byId('newModModal');
      var st = byId('nmStatus');
      if (st) { st.textContent = ''; st.className = 'st-modal-status'; }
      openOverlay(ov, closeNewModModal, byId('nmTemplate'));
    }

    function closeNewModModal() {
      closeOverlay(byId('newModModal'));
    }

    /* 3. Path Prompt Modal (Open Folder / New File) */
    var promptCallback = null;
    function openPathPrompt(title, label, placeholder, initialVal, onConfirm) {
      var ov = byId('pathPromptModal');
      var tEl = byId('pathPromptTitle');
      var lEl = byId('pathPromptLabel');
      var inp = byId('pathPromptInput');
      if (tEl) tEl.textContent = title || 'Enter Path';
      if (lEl) lEl.textContent = label || 'Path';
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

    /* 4. Publish to Workshop Modal */
    function openPublishModal() {
      var ov = byId('publishModal');
      var hl = byId('pubPreflightHeadline');
      var dt = byId('pubPreflightDetail');
      var bn = byId('pubPreflightBanner');
      var st = byId('pubModalStatus');
      if (bn) bn.className = 'st-banner info';
      if (hl) hl.textContent = 'Running offline Rule-46 bundle preflight...';
      if (dt) dt.textContent = 'Checking mod.json salt, manifest SHA-256, and content-addressed unit slices.';
      if (st) { st.textContent = ''; st.className = 'st-modal-status'; }
      openOverlay(ov, closePublishModal, byId('pubNotesInput'));
      post({ cmd: 'publishPreflight', notes: (byId('pubNotesInput') || {}).value || '' });
    }

    function closePublishModal() {
      closeOverlay(byId('publishModal'));
    }

    function onPublishPreflightResult(msg) {
      var bn = byId('pubPreflightBanner');
      var hl = byId('pubPreflightHeadline');
      var dt = byId('pubPreflightDetail');
      var st = byId('pubModalStatus');
      if (msg.key && pubKeyCtrl && pubKeyCtrl.noteKey) {
        pubKeyCtrl.noteKey(msg.key);
      } else if (msg.key && typeof publishingKey !== 'undefined') {
        var kn = byId('menuKeyNote');
        if (kn) kn.textContent = publishingKey.keyNote(msg.key);
      }
      if (msg.ok) {
        if (bn) bn.className = 'st-banner ok';
        if (hl) hl.textContent = 'Rule-46 Bundle Ready: ' + (msg.id || 'mod') + ' (' + msg.fileCount + ' files, ' + msg.unitCount + ' unit slices)';
        if (dt) dt.textContent = 'Manifest SHA-256: ' + String(msg.hash || '').slice(0, 24) + '... | Placeable: ' + (msg.placeable ? 'Yes' : 'Support-only');
        if (st) { st.textContent = 'Offline Workshop staging verified.'; st.className = 'st-modal-status ok'; }
      } else {
        if (bn) bn.className = 'st-banner danger';
        if (hl) hl.textContent = 'Workshop Preflight Refused';
        if (dt) dt.textContent = msg.error || 'Fix Rule-46 errors in the Problems drawer before publishing.';
        if (st) { st.textContent = 'Preflight failed.'; st.className = 'st-modal-status err'; }
      }
    }

    /* Bind static modal buttons */
    var nmSel = byId('nmTemplate');
    if (nmSel) nmSel.addEventListener('change', syncTemplateDesc);
    if (byId('btnCloseNewMod')) byId('btnCloseNewMod').addEventListener('click', closeNewModModal);
    if (byId('btnCancelNewMod')) byId('btnCancelNewMod').addEventListener('click', closeNewModModal);
    if (byId('btnConfirmNewMod')) {
      byId('btnConfirmNewMod').addEventListener('click', function () {
        var title = ((byId('nmTitle') || {}).value || '').trim() || 'New Doomforge Mod';
        var author = ((byId('nmAuthor') || {}).value || '').trim() || 'Author';
        var salt = ((byId('nmSalt') || {}).value || '').trim();
        var dir = ((byId('nmDir') || {}).value || '').trim();
        var tpl = ((byId('nmTemplate') || {}).value || 'enemy');
        var st = byId('nmStatus');
        if (st) { st.textContent = 'Scaffolding Rule-46 workspace...'; st.className = 'st-modal-status busy'; }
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

    if (byId('btnClosePublish')) byId('btnClosePublish').addEventListener('click', closePublishModal);
    if (byId('btnCancelPublish')) byId('btnCancelPublish').addEventListener('click', closePublishModal);
    if (byId('btnRunPublishPreflight')) {
      byId('btnRunPublishPreflight').addEventListener('click', function () {
        post({ cmd: 'publishPreflight', notes: (byId('pubNotesInput') || {}).value || '' });
      });
    }
    if (byId('btnPubKeyBackup')) {
      byId('btnPubKeyBackup').addEventListener('click', function () {
        if (pubKeyCtrl && pubKeyCtrl.openBackup) pubKeyCtrl.openBackup();
      });
    }
    if (byId('btnPubKeyRestore')) {
      byId('btnPubKeyRestore').addEventListener('click', function () {
        if (pubKeyCtrl && pubKeyCtrl.openRestore) pubKeyCtrl.openRestore();
      });
    }

    return {
      dialogs: dialogs,
      pubKey: pubKeyCtrl,
      setTemplates: setTemplates,
      openNewModModal: openNewModModal,
      closeNewModModal: closeNewModModal,
      openPathPrompt: openPathPrompt,
      closePathPrompt: closePathPrompt,
      openPublishModal: openPublishModal,
      closePublishModal: closePublishModal,
      onPublishPreflightResult: onPublishPreflightResult
    };
  }

  return { create: create };
})();
