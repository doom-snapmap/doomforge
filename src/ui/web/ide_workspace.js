/* ide_workspace.js -- Desktop IDE workspace primitives for the Doomforge shell:
 *  1. Semantic file/concept visuals (Lucide glyph + 7-tone --asset-* accent).
 *  2. Flush split-pane layout with draggable hairline splitters (col/row resize,
 *     double-click reset, keyboard nudge, persisted sizes, pane visibility toggles).
 *  3. Ctrl+K / Ctrl+P command palette with fuzzy ranking and keyboard navigation.
 *  4. Two-column property grid (filter, modified-only, category accordions, smart typed
 *     controls, drag-to-scrub numbers, color swatches, enums, toggles, path jump, reset,
 *     inline validation). Fields may carry explicit `kind`, `options`, `cat`, `label`,
 *     and `hint` overrides so visual editors (Logic, Timeline) can reuse the same grid.
 * Pure 7-bit ASCII.
 */
var DfIdeWorkspace = (function () {
  'use strict';

  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function iconSvg(icon) {
    return '<svg class="ui-icon" aria-hidden="true"><use href="#icon-' + icon + '"></use></svg>';
  }

  function toneIcon(icon, tone, extraClass) {
    return '<span class="df-ticon tone-' + (tone || 'muted') + (extraClass ? ' ' + extraClass : '') + '">' + iconSvg(icon) + '</span>';
  }

  /* -------------------------------------------------------------------------
   * 1. Semantic file visuals (mirrors Snapmap+ assets_browser tone mapping)
   * ------------------------------------------------------------------------- */
  function fileVisual(path, category) {
    var p = String(path || '').toLowerCase();
    var base = p.slice(p.lastIndexOf('/') + 1);
    var dot = base.lastIndexOf('.');
    var ext = dot > 0 ? base.slice(dot + 1) : '';
    function has(seg) { return p.indexOf(seg) !== -1; }

    if (base === 'mod.json') return { icon: 'key', tone: 'gold' };
    if (ext === 'lua') return { icon: 'braces', tone: 'blue' };
    if (has('editor/')) return { icon: 'sliders', tone: 'blue' };
    if (has('weapon')) return { icon: 'crosshair', tone: 'rust' };
    if (has('projectile')) return { icon: 'target', tone: 'rust' };
    if (has('particle')) return { icon: 'flame', tone: 'rust' };
    if (has('effects/') || has('/fx/') || p.indexOf('fx/') === 0) return { icon: 'sparkles', tone: 'violet' };
    if (has('material')) return { icon: 'swatch-book', tone: 'violet' };
    if (has('environment') || has('fog')) return { icon: 'cloud-fog', tone: 'teal' };
    if (has('collision')) return { icon: 'shield', tone: 'teal' };
    if (has('sound') || has('audio') || ext === 'wav' || ext === 'ogg' || ext === 'flac' || ext === 'bnk') return { icon: 'volume-2', tone: 'teal' };
    if (has('light')) return { icon: 'sun', tone: 'gold' };
    if (has('map-modules') || has('rooms/') || ext === 'map') return { icon: 'layers', tone: 'module' };
    if (has('anim') || ext === 'md6anim') return { icon: 'circle-play', tone: 'green' };
    if (has('skeleton') || has('rig')) return { icon: 'bone', tone: 'blue' };
    if (has('decal')) return { icon: 'grid', tone: 'green' };
    if (has('icon')) return { icon: 'sticker', tone: 'green' };
    if (ext === 'png' || ext === 'tga' || ext === 'dds' || ext === 'bimage' || ext === 'jpg' || has('images/') || has('textures/')) return { icon: 'image', tone: 'green' };
    if (ext === 'glb' || ext === 'gltf' || ext === 'fbx' || ext === 'obj' || ext === 'bmd6model' || ext === 'bmodel' || has('meshes/') || has('models/')) return { icon: 'box', tone: 'blue' };
    if (has('hud') || has('movies/') || ext === 'swf' || ext === 'bswf') return { icon: 'film', tone: 'violet' };
    if (ext === 'ttf' || ext === 'otf' || has('font')) return { icon: 'type', tone: 'blue' };
    if (has('entities/') || has('entitydef') || has('demon') || has('/ai/')) {
      if (has('prop')) return { icon: 'package', tone: 'blue' };
      return { icon: 'skull', tone: 'rust' };
    }
    if (ext === 'decl') return { icon: 'braces', tone: 'violet' };
    if (ext === 'json') return { icon: 'file-code', tone: 'muted' };
    if (category === 'model' || category === 'source') return { icon: 'box', tone: 'blue' };
    if (category === 'image') return { icon: 'image', tone: 'green' };
    if (category === 'audio') return { icon: 'volume-2', tone: 'teal' };
    if (category === 'world') return { icon: 'layers', tone: 'module' };
    return { icon: 'file', tone: 'muted' };
  }

  /* -------------------------------------------------------------------------
   * 2. Flush split-pane layout
   * ------------------------------------------------------------------------- */
  function createLayout(o) {
    var root = o.root;
    var byId = o.byId;
    var STORE_KEY = 'doomforge.layout.v2';
    var defaults = { left: 264, right: 520, bottom: 196 };
    var limits = { left: [180, 560], right: [340, 960], bottom: [96, 560] };
    var sizes = { left: defaults.left, right: defaults.right, bottom: defaults.bottom };
    var vis = { explorer: true, viewport: true };
    var drag = null;

    try {
      var saved = JSON.parse(window.localStorage.getItem(STORE_KEY) || 'null');
      if (saved && !o.ephemeral) {
        ['left', 'right', 'bottom'].forEach(function (k) {
          if (typeof saved[k] === 'number') sizes[k] = saved[k];
        });
      }
    } catch (e) {}

    function save() {
      if (o.ephemeral) return;
      try { window.localStorage.setItem(STORE_KEY, JSON.stringify(sizes)); } catch (e) {}
    }

    function apply() {
      root.style.setProperty('--df-left-w', Math.round(sizes.left) + 'px');
      root.style.setProperty('--df-right-w', Math.round(sizes.right) + 'px');
      root.style.setProperty('--df-bottom-h', Math.round(sizes.bottom) + 'px');
    }

    function clampSize(name, px) {
      var lim = limits[name];
      var v = Math.max(lim[0], Math.min(lim[1], px));
      var rw = root.clientWidth || 1440;
      var rh = root.clientHeight || 900;
      if (name === 'left') {
        var maxL = rw - (vis.viewport ? 300 : 0) - sizes.right - 8;
        v = Math.min(v, Math.max(lim[0], maxL));
      } else if (name === 'right') {
        var maxR = rw - (vis.viewport ? 300 : 0) - (vis.explorer ? sizes.left : 0) - 8;
        v = Math.min(v, Math.max(lim[0], maxR));
      } else if (name === 'bottom') {
        v = Math.min(v, Math.max(lim[0], rh - 260));
      }
      return v;
    }

    function setPaneSize(name, px) {
      if (!(name in sizes)) return;
      sizes[name] = clampSize(name, px);
      apply();
      save();
      if (o.onChange) o.onChange(getState());
    }

    function resetPane(name) {
      setPaneSize(name, defaults[name]);
    }

    function resetAll() {
      sizes = { left: defaults.left, right: defaults.right, bottom: defaults.bottom };
      setExplorerVisible(true);
      setViewportVisible(true);
      apply();
      save();
      if (o.onChange) o.onChange(getState());
    }

    function setExplorerVisible(v) {
      vis.explorer = !!v;
      var el = byId('leftSidebar');
      var sp = byId('splitLeft');
      if (el) el.hidden = !vis.explorer;
      if (sp) sp.hidden = !vis.explorer;
      var mi = byId('menuViewExplorer');
      if (mi) mi.setAttribute('aria-checked', vis.explorer ? 'true' : 'false');
      if (o.onChange) o.onChange(getState());
    }

    function setViewportVisible(v) {
      vis.viewport = !!v;
      var el = byId('viewportPanel');
      var sp = byId('splitRight');
      if (el) el.hidden = !vis.viewport;
      if (sp) sp.hidden = !vis.viewport;
      root.classList.toggle('df-no-viewport', !vis.viewport);
      var mi = byId('menuViewViewport');
      if (mi) mi.setAttribute('aria-checked', vis.viewport ? 'true' : 'false');
      if (o.onChange) o.onChange(getState());
    }

    function getState() {
      return {
        left: Math.round(sizes.left),
        right: Math.round(sizes.right),
        bottom: Math.round(sizes.bottom),
        explorer: vis.explorer,
        viewport: vis.viewport
      };
    }

    function beginDrag(el, e) {
      var name = el.getAttribute('data-split');
      drag = { el: el, name: name, x: e.clientX, y: e.clientY, start: sizes[name], pid: e.pointerId };
      el.classList.add('dragging');
      root.classList.add('df-resizing', name === 'bottom' ? 'df-resizing-row' : 'df-resizing-col');
      try { el.setPointerCapture(e.pointerId); } catch (err) {}
    }

    function moveDrag(e) {
      if (!drag) return;
      var dx = e.clientX - drag.x;
      var dy = e.clientY - drag.y;
      var delta = drag.name === 'left' ? dx : (drag.name === 'right' ? -dx : -dy);
      sizes[drag.name] = clampSize(drag.name, drag.start + delta);
      apply();
      if (o.onChange) o.onChange(getState());
    }

    function endDrag() {
      if (!drag) return;
      drag.el.classList.remove('dragging');
      try { drag.el.releasePointerCapture(drag.pid); } catch (err) {}
      root.classList.remove('df-resizing', 'df-resizing-row', 'df-resizing-col');
      drag = null;
      save();
    }

    var splitters = document.querySelectorAll('.df-splitter[data-split]');
    for (var i = 0; i < splitters.length; i++) {
      (function (el) {
        el.addEventListener('pointerdown', function (e) {
          if (e.button !== 0) return;
          e.preventDefault();
          beginDrag(el, e);
        });
        el.addEventListener('pointermove', moveDrag);
        el.addEventListener('pointerup', endDrag);
        el.addEventListener('pointercancel', endDrag);
        el.addEventListener('lostpointercapture', endDrag);
        el.addEventListener('dblclick', function () { resetPane(el.getAttribute('data-split')); });
        el.addEventListener('keydown', function (e) {
          var name = el.getAttribute('data-split');
          var step = e.shiftKey ? 64 : 16;
          var d = 0;
          if (name === 'bottom') {
            if (e.key === 'ArrowUp') d = step;
            else if (e.key === 'ArrowDown') d = -step;
          } else {
            if (e.key === 'ArrowRight') d = (name === 'left') ? step : -step;
            else if (e.key === 'ArrowLeft') d = (name === 'left') ? -step : step;
          }
          if (e.key === 'Enter' || e.key === 'Home') { e.preventDefault(); resetPane(name); return; }
          if (d) { e.preventDefault(); setPaneSize(name, sizes[name] + d); }
        });
      })(splitters[i]);
    }

    apply();

    return {
      setPaneSize: setPaneSize,
      resetPane: resetPane,
      resetAll: resetAll,
      setExplorerVisible: setExplorerVisible,
      toggleExplorer: function () { setExplorerVisible(!vis.explorer); return vis.explorer; },
      setViewportVisible: setViewportVisible,
      toggleViewport: function () { setViewportVisible(!vis.viewport); return vis.viewport; },
      getState: getState,
      defaults: defaults
    };
  }

  /* -------------------------------------------------------------------------
   * 3. Command palette
   * ------------------------------------------------------------------------- */
  function fuzzyMatch(query, text) {
    var q = String(query || '').toLowerCase().trim();
    var t = String(text || '').toLowerCase();
    if (!q) return { score: 0, idx: [] };
    if (!t) return null;
    var sub = t.indexOf(q);
    if (sub >= 0) {
      var idx = [];
      for (var i = 0; i < q.length; i++) idx.push(sub + i);
      var boundary = (sub === 0 || /[\s\/_.\-&]/.test(t.charAt(sub - 1))) ? 260 : 0;
      return { score: 1000 + boundary - sub * 3 - (t.length - q.length) * 0.4, idx: idx };
    }
    var ti = 0, prev = -2, score = 0, hits = [];
    for (var qi = 0; qi < q.length; qi++) {
      var ch = q.charAt(qi);
      if (ch === ' ') continue;
      var pos = t.indexOf(ch, ti);
      if (pos < 0) return null;
      score += (pos === prev + 1) ? 18 : 2;
      if (pos === 0 || /[\s\/_.\-&]/.test(t.charAt(pos - 1))) score += 12;
      hits.push(pos);
      prev = pos;
      ti = pos + 1;
    }
    return { score: score - t.length * 0.25, idx: hits };
  }

  function highlight(text, idx) {
    if (!idx || !idx.length) return escapeHtml(text);
    var set = {};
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

  function createCommandPalette(o) {
    var byId = o.byId;
    var overlay = byId('commandPalette');
    var input = byId('cmdkInput');
    var list = byId('cmdkList');
    var countEl = byId('cmdkCount');
    var GROUP_ORDER = ['Suggested', 'Files', 'Commands', 'Views', 'Shading', 'Camera', 'Game Assets', 'Settings'];
    var GROUP_LIMIT = { Suggested: 8, Files: 12, Commands: 10, Views: 8, Shading: 10, Camera: 4, 'Game Assets': 8, Settings: 4 };
    var flat = [];
    var sel = 0;
    var lastFocus = null;

    function rank(query) {
      var items = o.getItems() || [];
      var q = String(query || '').trim();
      var buckets = {};
      items.forEach(function (it) {
        if (!q) {
          if (!it.suggested && it.group !== 'Files') return;
          var g0 = it.suggested ? 'Suggested' : it.group;
          (buckets[g0] = buckets[g0] || []).push({ it: it, score: 0, idx: [] });
          return;
        }
        var m = fuzzyMatch(q, it.label);
        var best = m ? { score: m.score, idx: m.idx } : null;
        var md = it.detail ? fuzzyMatch(q, it.detail) : null;
        if (md && (!best || md.score * 0.55 > best.score)) best = { score: md.score * 0.55, idx: [] };
        var mk = it.keywords ? fuzzyMatch(q, it.keywords) : null;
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
            toneIcon(r.it.icon || 'chevron-right', r.it.tone || 'muted') +
            '<span class="df-cmdk-label">' + highlight(r.it.label, r.idx) + '</span>' +
            '<span class="df-cmdk-detail">' + escapeHtml(r.it.detail || '') + '</span>' +
            (r.it.hint ? '<kbd class="df-kbd">' + escapeHtml(r.it.hint) + '</kbd>' : '') +
            '</button>';
        });
      });
      if (!flat.length) html = '<div class="df-cmdk-empty">No matching files, assets, or commands.</div>';
      list.innerHTML = html;
      if (countEl) countEl.textContent = flat.length + (flat.length === 1 ? ' result' : ' results');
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
      overlay.hidden = false;
      input.value = query || '';
      render();
      setTimeout(function () { input.focus(); input.select(); }, 0);
    }

    function close() {
      if (overlay.hidden) return;
      overlay.hidden = true;
      if (lastFocus && lastFocus.focus) {
        try { lastFocus.focus(); } catch (e) {}
      }
    }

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

  /* -------------------------------------------------------------------------
   * 4. Two-column property grid
   * ------------------------------------------------------------------------- */
  var ENUMS = {
    type: ['enemy', 'weapon', 'prop', 'pickup', 'projectile', 'hud', 'layered', 'module', 'skin', 'light', 'sound', 'fx'],
    standin: ['imp', 'possessed', 'soldier', 'hellknight', 'baron', 'revenant', 'mancubus', 'cacodemon', 'pinky', 'spectre', 'summoner', 'lostsoul', 'cyberdemon', 'marine']
  };

  var CATS = [
    { id: 'identity', label: 'Identity', icon: 'braces', tone: 'blue' },
    { id: 'stats', label: 'Stats & Gameplay', icon: 'activity', tone: 'rust' },
    { id: 'appearance', label: 'Appearance', icon: 'swatch-book', tone: 'violet' },
    { id: 'assets', label: 'Assets & Paths', icon: 'link', tone: 'teal' },
    { id: 'options', label: 'Options', icon: 'sliders', tone: 'gold' },
    { id: 'other', label: 'Other', icon: 'circle-dot', tone: 'muted' }
  ];

  var IDENTITY_KEYS = /^(name|type|standin|title|description|inherit|class|category|display_?name|tag|author|version|id)$/i;
  var COLOR_RE = /^\{?\s*(-?\d*\.?\d+)\s*,\s*(-?\d*\.?\d+)\s*,\s*(-?\d*\.?\d+)\s*(,\s*(-?\d*\.?\d+)\s*)?\}?$/;
  var PATH_EXT_RE = /\.(decl|lua|png|tga|dds|glb|gltf|fbx|obj|wav|ogg|bmd6model|md6|md6anim|json|swf|bswf|bimage|map|ttf)$/i;

  function leafKey(key) {
    var i = key.lastIndexOf('.');
    return i >= 0 ? key.slice(i + 1) : key;
  }

  function classifyField(f) {
    var k = leafKey(f.key).toLowerCase();
    var v = String(f.value == null ? '' : f.value);
    if (f.kind || f.options || f.cat) {
      var ek = f.kind || (f.options ? 'enum' : (f.type === 'bool' ? 'bool' : (f.type === 'number' ? 'number' : 'string')));
      return { kind: ek, cat: f.cat || 'other' };
    }
    var isColor = /colou?r|tint/.test(k) && COLOR_RE.test(v);
    var isPath = !isColor && f.type !== 'number' && f.type !== 'bool' && (PATH_EXT_RE.test(v) || (v.indexOf('/') > 0 && !/\s/.test(v)) || /(^|_)(model|mesh|script|sound|icon|image|texture|anim|path|file)$/.test(k));
    var kind = f.type === 'bool' ? 'bool' : (f.type === 'number' ? 'number' : (isColor ? 'color' : (ENUMS[k] ? 'enum' : (isPath ? 'path' : 'string'))));
    var cat = 'other';
    if (IDENTITY_KEYS.test(k)) cat = 'identity';
    else if (kind === 'color' || /colou?r|emissive|alpha|twosided|tint|opacity|glow|skin|decal|translucen|blend/.test(k)) cat = 'appearance';
    else if (kind === 'path') cat = 'assets';
    else if (kind === 'number' || /health|damage|speed|armor|mass|radius|range|rate|count|scale|time|duration|delay|ammo|cost|spread|force/.test(k)) cat = 'stats';
    else if (kind === 'bool') cat = 'options';
    return { kind: kind, cat: cat };
  }

  function parseColor(v) {
    var m = COLOR_RE.exec(String(v || ''));
    if (!m) return null;
    var c = [parseFloat(m[1]), parseFloat(m[2]), parseFloat(m[3]), m[5] != null ? parseFloat(m[5]) : null];
    var unit = (c[0] <= 1 && c[1] <= 1 && c[2] <= 1);
    return { c: c, unit: unit, braces: /^\s*\{/.test(String(v)) };
  }

  function colorToHex(pc) {
    function h(x) {
      var n = Math.round(Math.max(0, Math.min(255, pc.unit ? x * 255 : x)));
      return (n < 16 ? '0' : '') + n.toString(16);
    }
    return '#' + h(pc.c[0]) + h(pc.c[1]) + h(pc.c[2]);
  }

  function hexToTuple(hex, pc) {
    var r = parseInt(hex.slice(1, 3), 16), g = parseInt(hex.slice(3, 5), 16), b = parseInt(hex.slice(5, 7), 16);
    var comps = pc && pc.unit !== false
      ? [r / 255, g / 255, b / 255].map(function (x) { return String(Math.round(x * 1000) / 1000); })
      : [String(r), String(g), String(b)];
    if (pc && pc.c[3] != null) comps.push(String(pc.c[3]));
    var body = comps.join(', ');
    return (pc && !pc.braces) ? body : '{ ' + body + ' }';
  }

  function decimalsOf(v) {
    var s = String(v);
    var d = s.indexOf('.');
    return d < 0 ? 0 : Math.min(4, s.length - d - 1);
  }

  function renderPropertyGrid(host, o) {
    var fields = o.fields || [];
    var baseline = o.baseline || {};
    var filter = String(o.filter || '').toLowerCase().trim();
    var collapsed = o.collapsed || {};
    var cats = (o.categories && o.categories.length) ? o.categories : CATS;
    var stats = { rows: 0, visibleRows: 0, enumSelects: 0, boolToggles: 0, colorSwatches: 0, scrubLabels: 0, categories: 0, modified: 0 };
    host.innerHTML = '';

    if (!fields.length) {
      host.innerHTML = '<div class="df-pg-empty">' + escapeHtml(o.emptyText || 'Open a .decl or .json file to edit its properties.') + '</div>';
      return stats;
    }

    var byCat = {};
    fields.forEach(function (f) {
      var cls = classifyField(f);
      var base = Object.prototype.hasOwnProperty.call(baseline, f.key) ? baseline[f.key] : f.value;
      var modified = String(base) !== String(f.value);
      stats.rows++;
      if (modified) stats.modified++;
      if (filter && f.key.toLowerCase().indexOf(filter) === -1 && String(f.value).toLowerCase().indexOf(filter) === -1) return;
      if (o.modifiedOnly && !modified) return;
      (byCat[cls.cat] = byCat[cls.cat] || []).push({ f: f, cls: cls, base: base, modified: modified });
    });

    var knownCats = {};
    cats.forEach(function (c) { knownCats[c.id] = true; });
    Object.keys(byCat).forEach(function (cid) {
      if (!knownCats[cid]) { (byCat.other = byCat.other || []).push.apply(byCat.other, byCat[cid]); delete byCat[cid]; }
    });
    if (byCat.other && !knownCats.other) cats = cats.concat([{ id: 'other', label: 'Other', icon: 'circle-dot', tone: 'muted' }]);

    cats.forEach(function (cat) {
      var rows = byCat[cat.id];
      if (!rows || !rows.length) return;
      stats.categories++;
      var sec = document.createElement('div');
      sec.className = 'df-pg-cat' + (collapsed[cat.id] ? ' collapsed' : '');
      sec.setAttribute('data-cat', cat.id);
      var head = document.createElement('button');
      head.type = 'button';
      head.className = 'df-pg-cat-head';
      head.setAttribute('aria-expanded', collapsed[cat.id] ? 'false' : 'true');
      head.innerHTML = '<svg class="ui-icon df-pg-caret"><use href="#icon-chevron-down"></use></svg>' +
        toneIcon(cat.icon, cat.tone) + '<span>' + escapeHtml(cat.label) + '</span>' +
        '<span class="df-pg-cat-count">' + rows.length + '</span>';
      head.addEventListener('click', function () {
        var isCol = sec.classList.toggle('collapsed');
        head.setAttribute('aria-expanded', isCol ? 'false' : 'true');
        if (o.onToggleCategory) o.onToggleCategory(cat.id, isCol);
      });
      sec.appendChild(head);

      var body = document.createElement('div');
      body.className = 'df-pg-rows';
      rows.forEach(function (r) {
        body.appendChild(buildRow(r));
        stats.visibleRows++;
      });
      sec.appendChild(body);
      host.appendChild(sec);
    });

    if (!stats.visibleRows) {
      host.innerHTML = '<div class="df-pg-empty">No properties match the current filter.</div>';
    }
    return stats;

    function buildRow(r) {
      var f = r.f;
      var row = document.createElement('div');
      row.className = 'df-pg-row' + (r.modified ? ' modified' : '');
      row.setAttribute('data-key', f.key);
      row.setAttribute('data-kind', r.cls.kind);

      var label = document.createElement('div');
      label.className = 'df-pg-label' + (r.cls.kind === 'number' ? ' scrub' : '');
      label.title = (f.hint ? f.hint + ' - ' : '') + f.key + (r.cls.kind === 'number' ? ' (drag to scrub; Shift fine, Alt coarse)' : '');
      label.innerHTML = '<span>' + escapeHtml(f.label || f.key) + '</span>';
      row.appendChild(label);

      var ctl = document.createElement('div');
      ctl.className = 'df-pg-ctl';
      row.appendChild(ctl);

      function commit(val) {
        if (String(val) === String(f.value)) return;
        if (o.onCommit) o.onCommit(f.key, String(val));
      }

      var kind = r.cls.kind;
      if (kind === 'bool') {
        var raw = String(f.value).toLowerCase();
        var yesNo = (raw === 'yes' || raw === 'no');
        var lab = document.createElement('label');
        lab.className = 'ti-toggle';
        lab.innerHTML = '<input type="checkbox" class="ti-toggle-input"' + ((raw === 'true' || raw === 'yes' || raw === '1') ? ' checked' : '') +
          ' aria-label="' + escapeHtml(f.key) + '"><span class="ti-toggle-track"></span><span class="ti-toggle-text">' + escapeHtml(f.value) + '</span>';
        var cb = lab.querySelector('input');
        cb.addEventListener('change', function () {
          var v = yesNo ? (cb.checked ? 'yes' : 'no') : (cb.checked ? 'true' : 'false');
          lab.querySelector('.ti-toggle-text').textContent = v;
          commit(v);
        });
        ctl.appendChild(lab);
        stats.boolToggles++;
      } else if (kind === 'readonly') {
        var ro = document.createElement('span');
        ro.className = 'df-pg-readonly';
        ro.textContent = String(f.value == null ? '' : f.value);
        ro.title = ro.textContent;
        ctl.appendChild(ro);
      } else if (kind === 'text') {
        var tx = document.createElement('textarea');
        tx.className = 'df-pg-textarea';
        tx.spellcheck = false;
        tx.rows = Math.max(3, Math.min(10, String(f.value || '').split('\n').length + 1));
        tx.value = String(f.value == null ? '' : f.value);
        tx.setAttribute('aria-label', f.label || f.key);
        tx.addEventListener('change', function () { commit(tx.value); });
        tx.addEventListener('keydown', function (e) {
          if (e.key === 'Escape') { tx.value = String(f.value == null ? '' : f.value); tx.blur(); }
        });
        ctl.appendChild(tx);
        row.classList.add('df-pg-row-tall');
      } else if (kind === 'enum') {
        var srcOpts = f.options || ENUMS[leafKey(f.key).toLowerCase()] || [];
        var opts = srcOpts.map(function (x) { return (x && typeof x === 'object') ? x : { value: String(x), label: String(x) }; });
        var curV = String(f.value == null ? '' : f.value).replace(/^"|"$/g, '');
        if (!opts.some(function (x) { return x.value === curV; })) opts.unshift({ value: curV, label: curV });
        var sel = document.createElement('select');
        sel.setAttribute('aria-label', f.label || f.key);
        sel.innerHTML = opts.map(function (x) { return '<option value="' + escapeHtml(x.value) + '"' + (x.value === curV ? ' selected' : '') + '>' + escapeHtml(x.label) + '</option>'; }).join('');
        sel.addEventListener('change', function () { commit(sel.value); });
        ctl.appendChild(sel);
        stats.enumSelects++;
      } else if (kind === 'color') {
        var pc = parseColor(f.value);
        var sw = document.createElement('input');
        sw.type = 'color';
        sw.value = pc ? colorToHex(pc) : '#000000';
        sw.title = 'Pick color';
        sw.setAttribute('aria-label', f.key + ' color');
        var tup = document.createElement('input');
        tup.type = 'text';
        tup.className = 'mono';
        tup.value = String(f.value);
        tup.setAttribute('aria-label', f.key);
        sw.addEventListener('input', function () { tup.value = hexToTuple(sw.value, pc); });
        sw.addEventListener('change', function () { commit(hexToTuple(sw.value, pc)); });
        tup.addEventListener('change', function () {
          if (!COLOR_RE.test(tup.value)) { setInvalid('Enter 3 or 4 comma-separated numbers'); return; }
          setInvalid('');
          commit(tup.value);
        });
        ctl.appendChild(sw);
        ctl.appendChild(tup);
        stats.colorSwatches++;
      } else {
        var inp = document.createElement('input');
        inp.type = 'text';
        inp.value = String(f.value).replace(/^"(.*)"$/, '$1');
        inp.setAttribute('aria-label', f.key);
        if (kind === 'path' || kind === 'number') inp.className = 'mono';
        if (kind === 'number') {
          inp.addEventListener('input', function () {
            setInvalid(isFinite(parseFloat(inp.value)) && /^\s*-?\d*\.?\d+(e-?\d+)?\s*$/i.test(inp.value) ? '' : 'Enter a number');
          });
          inp.addEventListener('change', function () {
            if (row.classList.contains('invalid')) return;
            commit(inp.value.trim());
          });
          attachScrub(label, inp);
          stats.scrubLabels++;
        } else {
          inp.addEventListener('change', function () { commit(inp.value); });
        }
        inp.addEventListener('keydown', function (e) {
          if (e.key === 'Enter') { e.preventDefault(); inp.blur(); }
          else if (e.key === 'Escape') { inp.value = String(f.value).replace(/^"(.*)"$/, '$1'); setInvalid(''); inp.blur(); }
        });
        ctl.appendChild(inp);
        if (kind === 'path') {
          var jb = document.createElement('button');
          jb.type = 'button';
          jb.className = 'df-icon-btn';
          jb.title = 'Open referenced file';
          jb.setAttribute('aria-label', 'Open referenced file');
          jb.innerHTML = iconSvg('external-link');
          jb.addEventListener('click', function () { if (o.onJump) o.onJump(inp.value); });
          ctl.appendChild(jb);
        }
      }

      if (r.modified) {
        var rb = document.createElement('button');
        rb.type = 'button';
        rb.className = 'df-pg-reset';
        rb.textContent = 'Reset';
        rb.title = 'Restore ' + String(r.base);
        rb.addEventListener('click', function () { if (o.onCommit) o.onCommit(f.key, String(r.base)); });
        ctl.appendChild(rb);
      }

      var hint = null;
      function setInvalid(msg) {
        row.classList.toggle('invalid', !!msg);
        if (msg && !hint) {
          hint = document.createElement('div');
          hint.className = 'df-pg-hint';
          row.appendChild(hint);
        }
        if (hint) {
          hint.textContent = msg || '';
          hint.hidden = !msg;
        }
      }

      function attachScrub(lbl, field) {
        lbl.addEventListener('pointerdown', function (e) {
          if (e.button !== 0) return;
          var v0 = parseFloat(field.value);
          if (!isFinite(v0)) return;
          e.preventDefault();
          var x0 = e.clientX;
          var dec = decimalsOf(field.value);
          var baseStep = dec > 0 ? Math.pow(10, -dec) : 1;
          var moved = false;
          try { lbl.setPointerCapture(e.pointerId); } catch (err) {}
          function mv(ev) {
            var mult = ev.shiftKey ? 0.1 : (ev.altKey ? 10 : 1);
            var nv = v0 + (ev.clientX - x0) * baseStep * mult;
            var shownDec = Math.max(dec, ev.shiftKey ? dec + 1 : dec);
            field.value = shownDec > 0 ? nv.toFixed(shownDec) : String(Math.round(nv));
            moved = true;
          }
          function up() {
            lbl.removeEventListener('pointermove', mv);
            lbl.removeEventListener('pointerup', up);
            lbl.removeEventListener('pointercancel', up);
            if (moved) commit(field.value);
          }
          lbl.addEventListener('pointermove', mv);
          lbl.addEventListener('pointerup', up);
          lbl.addEventListener('pointercancel', up);
        });
      }

      return row;
    }
  }

  return {
    escapeHtml: escapeHtml,
    iconSvg: iconSvg,
    toneIcon: toneIcon,
    fileVisual: fileVisual,
    createLayout: createLayout,
    createCommandPalette: createCommandPalette,
    fuzzyMatch: fuzzyMatch,
    renderPropertyGrid: renderPropertyGrid,
    classifyField: classifyField
  };
})();
