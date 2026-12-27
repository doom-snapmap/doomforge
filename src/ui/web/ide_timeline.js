/* ide_timeline.js -- Doomforge Phase 6 Flush Multi-Track Frame & Curve Dope-Sheet Timeline
 * (#paneTimeline):
 *  1. 32px flush transport toolbar: timeline selector + 4 starter templates
 *     (Weapon Reload & Draw, Actor Attack & Hit Window, Glory Kill Sync, FX Emissive Curve),
 *     Play/Pause, Frame readout ("Frame 12 / 60"), FPS (30/60) & Frames (numFrames) inputs,
 *     + Add Event menu, and single .btn.primary "Apply to Decl".
 *  2. Frame ruler 0..numFrames with draggable playhead scrubber calling
 *     window.DoomforgeViewport.setPreviewFrame(frame, numFrames) live, plus shaded blend-out
 *     warning zone on final frame (numFrames - 1) enforcing safe clamp <= numFrames - 2.
 *  3. 5 semantic Lucide-icon tracks:
 *     - Audio (ae_sound)         (.ab-teal   #icon-volume-2)
 *     - FX & Particles (ae_fx)   (.ab-violet #icon-sparkles)
 *     - Combat & Hit Window      (.ab-rust   #icon-crosshair, duration range bars [start..end])
 *     - Weapon & Gore Sync       (.ab-gold   #icon-zap)
 *     - Emissive / Parm Curve    (.ab-green  #icon-activity, interactive SVG curve [0..1+])
 *  4. Integer-frame snapping <= numFrames - 2, Properties inspector integration, keyboard
 *     Delete/Backspace & Undo/Redo, and compilation via vscriptSaveCompile.
 * Pure 7-bit ASCII.
 */
var DfTimeline = (function () {
  'use strict';

  var HISTORY_LIMIT = 160;
  var CURVE_MAX_DEFAULT = 2.0;

  var TRACK_SPECS = [
    { id: 'sound', kind: 'sound', label: 'Audio (ae_sound)', tone: 'teal', ab: 'ab-teal', icon: 'volume-2', defVal: 'sound/weapons/plasma_rifle/reload_clip_out' },
    { id: 'fx', kind: 'fx', label: 'FX & Particles (ae_fx)', tone: 'violet', ab: 'ab-violet', icon: 'sparkles', defVal: 'fx/weapon/plasma_vent_steam' },
    { id: 'hit_window', kind: 'hit_window', label: 'Combat & Hit Window', tone: 'rust', ab: 'ab-rust', icon: 'crosshair', isRange: true, defVal: 'melee_slash_right' },
    { id: 'weapon_sync', kind: 'weapon_sync', label: 'Weapon & Gore Sync', tone: 'gold', ab: 'ab-gold', icon: 'zap', defVal: 'ae_ammoReload' },
    { id: 'renderparm_curve', kind: 'renderparm_curve', label: 'Emissive / Parm Curve', tone: 'green', ab: 'ab-green', icon: 'activity', isCurve: true, parm: 'emissiveScale' }
  ];

  var TEMPLATES = [
    { id: 'weapon-reload', label: 'Weapon Reload & Draw', fps: 60, numFrames: 60, anim: 'reload', targetDecl: 'entities/sentinel_weapon.decl' },
    { id: 'actor-attack', label: 'Actor Attack & Hit Window', fps: 30, numFrames: 42, anim: 'melee_slash', targetDecl: 'entities/sentinel_striker.decl' },
    { id: 'glory-kill', label: 'Glory Kill Sync', fps: 60, numFrames: 54, anim: 'sync_glory_front', targetDecl: 'entities/sentinel_striker.decl' },
    { id: 'fx-curve', label: 'FX Emissive Curve', fps: 60, numFrames: 48, anim: 'charge_loop', targetDecl: 'materials/sentinel_coil.decl' }
  ];

  function clamp(v, lo, hi) { return v < lo ? lo : (v > hi ? hi : v); }
  function clone(o) { return JSON.parse(JSON.stringify(o)); }
  function slugify(s) {
    var t = String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
    return t || 'timeline';
  }
  function baseName(rel) {
    var s = String(rel || '');
    s = s.slice(s.lastIndexOf('/') + 1);
    return s.replace(/\.timeline\.json$/i, '').replace(/\.json$/i, '');
  }
  function parseMaybeJson(v) {
    if (v && typeof v === 'object') return v;
    if (typeof v === 'string' && v.trim()) {
      try { return JSON.parse(v); } catch (e) { return null; }
    }
    return null;
  }
  function safeMaxFrame(numFrames) {
    return Math.max(0, (parseInt(numFrames, 10) || 2) - 2);
  }
  function clampSafeFrame(frame, numFrames) {
    return clamp(Math.round(Number(frame) || 0), 0, safeMaxFrame(numFrames));
  }

  function buildStarterTemplate(templateId, name, targetDeclOpt) {
    var tpl = TEMPLATES[0];
    for (var i = 0; i < TEMPLATES.length; i++) if (TEMPLATES[i].id === templateId) tpl = TEMPLATES[i];
    var slug = slugify(name || tpl.id);
    var nf = tpl.numFrames;
    var doc = {
      format: 'doomforge.timeline/1',
      name: slug,
      template: tpl.id,
      fps: tpl.fps,
      num_frames: nf,
      anim: tpl.anim,
      target_decl: targetDeclOpt || tpl.targetDecl,
      tracks: [
        { id: 'sound', kind: 'sound', events: [] },
        { id: 'fx', kind: 'fx', events: [] },
        { id: 'hit_window', kind: 'hit_window', events: [] },
        { id: 'weapon_sync', kind: 'weapon_sync', events: [] },
        { id: 'renderparm_curve', kind: 'renderparm_curve', parm: 'emissiveScale', keys: [] }
      ]
    };
    function tr(k) {
      for (var j = 0; j < doc.tracks.length; j++) if (doc.tracks[j].kind === k) return doc.tracks[j];
      return doc.tracks[0];
    }
    if (tpl.id === 'actor-attack') {
      tr('sound').events.push(
        { id: 'ev1', frame: 4, value: 'sound/ai/imp/melee_windup', params: { joint: 'head' } },
        { id: 'ev2', frame: 14, value: 'sound/ai/imp/claw_whoosh', params: { joint: 'fx_hand_r' } }
      );
      tr('fx').events.push(
        { id: 'ev3', frame: 12, value: 'fx/ai/claw_arc_ember', params: { socket: 'fx_hand_r' } }
      );
      tr('hit_window').events.push(
        { id: 'ev4', frame: 13, end_frame: 22, value: 'melee_claw_right', params: { damage: 35, impulse: 180 } }
      );
      tr('weapon_sync').events.push(
        { id: 'ev5', frame: 28, value: 'ae_recoveryOpen', sub_kind: 'weapon_sync', params: { allowInterrupt: true } }
      );
      tr('renderparm_curve').keys = [
        { id: 'k1', frame: 0, value: 0.2 },
        { id: 'k2', frame: 13, value: 1.5 },
        { id: 'k3', frame: 24, value: 0.4 },
        { id: 'k4', frame: 38, value: 0.2 }
      ];
    } else if (tpl.id === 'glory-kill') {
      tr('sound').events.push(
        { id: 'ev1', frame: 3, value: 'sound/player/glory_kill_grab', params: { joint: 'chest' } },
        { id: 'ev2', frame: 24, value: 'sound/gore/impact_crunch', params: { joint: 'head' } }
      );
      tr('fx').events.push(
        { id: 'ev3', frame: 24, value: 'fx/gore/blood_spray_heavy', params: { socket: 'head_weakpoint' } }
      );
      tr('hit_window').events.push(
        { id: 'ev4', frame: 6, end_frame: 44, value: 'sync_invulnerable_window', params: { lockPlayer: true } }
      );
      tr('weapon_sync').events.push(
        { id: 'ev5', frame: 24, value: 'gore_hide_head', sub_kind: 'gore_vis', params: { wound: 'wound_head', dropLoot: true } },
        { id: 'ev6', frame: 46, value: 'ae_syncRelease', sub_kind: 'weapon_sync', params: {} }
      );
      tr('renderparm_curve').keys = [
        { id: 'k1', frame: 0, value: 1.0 },
        { id: 'k2', frame: 24, value: 1.8 },
        { id: 'k3', frame: 48, value: 0.0 }
      ];
    } else if (tpl.id === 'fx-curve') {
      tr('sound').events.push(
        { id: 'ev1', frame: 2, value: 'sound/fx/coil_hum_rise', params: {} }
      );
      tr('fx').events.push(
        { id: 'ev2', frame: 18, value: 'fx/energy/argent_arc_burst', params: { socket: 'origin' } }
      );
      tr('renderparm_curve').keys = [
        { id: 'k1', frame: 0, value: 0.15 },
        { id: 'k2', frame: 16, value: 1.85 },
        { id: 'k3', frame: 28, value: 0.55 },
        { id: 'k4', frame: 44, value: 1.25 }
      ];
    } else {
      /* weapon-reload (default 60 frames @ 60 fps) */
      tr('sound').events.push(
        { id: 'ev1', frame: 8, value: 'sound/weapons/plasma_rifle/reload_clip_out', params: { channel: 'weapon' } },
        { id: 'ev2', frame: 34, value: 'sound/weapons/plasma_rifle/reload_clip_in', params: { channel: 'weapon' } },
        { id: 'ev3', frame: 48, value: 'sound/weapons/plasma_rifle/reload_charge', params: { channel: 'weapon' } }
      );
      tr('fx').events.push(
        { id: 'ev4', frame: 10, value: 'fx/weapon/plasma_vent_steam', params: { socket: 'muzzle' } },
        { id: 'ev5', frame: 48, value: 'fx/weapon/plasma_ready_flash', params: { socket: 'muzzle' } }
      );
      tr('hit_window').events.push(
        { id: 'ev6', frame: 14, end_frame: 38, value: 'reload_cancel_guard', params: { blockFire: true } }
      );
      tr('weapon_sync').events.push(
        { id: 'ev7', frame: 36, value: 'ae_ammoReload', sub_kind: 'weapon_sync', params: { refillClip: true } },
        { id: 'ev8', frame: 52, value: 'ae_readyToFire', sub_kind: 'weapon_sync', params: {} }
      );
      tr('renderparm_curve').keys = [
        { id: 'k1', frame: 0, value: 1.0 },
        { id: 'k2', frame: 12, value: 0.15 },
        { id: 'k3', frame: 36, value: 0.35 },
        { id: 'k4', frame: 50, value: 1.45 },
        { id: 'k5', frame: 58, value: 1.0 }
      ];
    }
    return doc;
  }

  function normalizeDoc(doc) {
    if (!doc || typeof doc !== 'object') doc = buildStarterTemplate('weapon-reload', 'weapon_reload', '');
    if (!doc.format) doc.format = 'doomforge.timeline/1';
    doc.fps = (parseInt(doc.fps, 10) === 30) ? 30 : 60;
    doc.num_frames = clamp(parseInt(doc.num_frames || doc.numFrames || 60, 10) || 60, 4, 600);
    delete doc.numFrames;
    if (!doc.name) doc.name = 'weapon_reload';
    if (!doc.anim) doc.anim = 'reload';
    if (doc.target_decl === undefined) doc.target_decl = doc.targetDecl || '';
    delete doc.targetDecl;

    var rawTracks = Array.isArray(doc.tracks) ? doc.tracks : [];
    var byKind = {};
    var goreEvents = [];
    rawTracks.forEach(function (t) {
      if (!t || typeof t !== 'object') return;
      var k = String(t.kind || t.id || '');
      if (k === 'gore_vis') {
        (t.events || t.markers || []).forEach(function (ev) {
          var ce = clone(ev);
          ce.sub_kind = 'gore_vis';
          goreEvents.push(ce);
        });
        return;
      }
      byKind[k] = t;
    });

    var seq = 0;
    function nextEvId(prefix) { seq++; return prefix + seq; }

    var maxSafe = safeMaxFrame(doc.num_frames);
    var clampedCount = 0;
    var normTracks = TRACK_SPECS.map(function (spec) {
      var src = byKind[spec.kind] || {};
      if (spec.isCurve) {
        var rawKeys = Array.isArray(src.keys) ? src.keys : (Array.isArray(src.keyframes) ? src.keyframes : (Array.isArray(src.events) ? src.events : []));
        var keys = rawKeys.map(function (k) {
          var rawF = Math.round(Number(k.frame) || 0);
          var cf = clampSafeFrame(rawF, doc.num_frames);
          if (cf !== rawF) clampedCount++;
          var val = Number(k.value);
          if (!isFinite(val)) val = 1.0;
          return {
            id: String(k.id || nextEvId('k')),
            frame: cf,
            value: Math.max(0, Math.round(val * 1000) / 1000)
          };
        });
        keys.sort(function (a, b) { return a.frame - b.frame; });
        return {
          id: spec.id,
          kind: spec.kind,
          parm: String(src.parm || spec.parm || 'emissiveScale'),
          keys: keys
        };
      }
      var rawEvs = (Array.isArray(src.events) ? src.events : (Array.isArray(src.markers) ? src.markers : [])).slice();
      if (spec.kind === 'weapon_sync' && goreEvents.length) {
        rawEvs = rawEvs.concat(goreEvents);
      }
      var evs = rawEvs.map(function (e) {
        var rawF = Math.round(Number(e.frame !== undefined ? e.frame : e.start_frame) || 0);
        var cf = clampSafeFrame(rawF, doc.num_frames);
        if (cf !== rawF) clampedCount++;
        var out = {
          id: String(e.id || nextEvId('ev')),
          frame: cf,
          value: String(e.value !== undefined ? e.value : (e.event || e.sound || e.fx || spec.defVal)),
          params: (e.params && typeof e.params === 'object') ? clone(e.params) : {}
        };
        if (spec.isRange) {
          var rawEnd = e.end_frame !== undefined ? Number(e.end_frame) : (e.endFrame !== undefined ? Number(e.endFrame) : (cf + 6));
          var ce = clamp(Math.round(isFinite(rawEnd) ? rawEnd : cf + 4), cf, maxSafe);
          if (ce !== Math.round(rawEnd)) clampedCount++;
          out.end_frame = ce;
        }
        if (spec.kind === 'weapon_sync') {
          out.sub_kind = e.sub_kind === 'gore_vis' ? 'gore_vis' : 'weapon_sync';
        }
        return out;
      });
      evs.sort(function (a, b) { return a.frame - b.frame; });
      return { id: spec.id, kind: spec.kind, events: evs };
    });

    doc.tracks = normTracks;
    return clampedCount;
  }

  function serializeTimelineDoc(doc) {
    var out = clone(doc);
    /* Split gore_vis events into a sibling gore_vis track if present while keeping weapon_sync clean,
       so compilers checking either weapon_sync or gore_vis tracks receive exact events. */
    var goreEvs = [];
    out.tracks.forEach(function (t) {
      if (t.kind === 'weapon_sync' && Array.isArray(t.events)) {
        var keep = [];
        t.events.forEach(function (e) {
          var ce = clone(e);
          if (ce.sub_kind === 'gore_vis') {
            delete ce.sub_kind;
            goreEvs.push(ce);
          } else {
            delete ce.sub_kind;
            keep.push(ce);
          }
        });
        t.events = keep;
      }
    });
    if (goreEvs.length) {
      out.tracks.push({ id: 'gore_vis', kind: 'gore_vis', events: goreEvs });
    }
    return JSON.stringify(out, null, 2) + '\n';
  }

  /* ---------------------------------------------------------------------
   * Controller
   * --------------------------------------------------------------------- */
  function create(host) {
    var esc = host.escapeHtml;
    var icon = host.iconSvg;
    var toneIcon = host.toneIcon;
    var els = {};
    var S = {
      active: false,
      docs: [],
      docsRequested: false,
      relPath: '',
      doc: null,
      dirty: false,
      unsaved: true,
      compiling: false,
      compileStarted: 0,
      lastClamped: 0,
      playhead: 0,
      playing: false,
      rafId: 0,
      lastTickMs: 0,
      playAccum: 0,
      sel: null, /* { trackKind, itemId } */
      undo: [],
      redo: [],
      pendingInit: null,
      addMenuOpen: false,
      subjectPath: '',
      subjectMd6Decl: '',
      subjectClips: [],
      subjectJoints: [],
      subjectRequested: false
    };
    var drag = null;

    function $(id) { return host.byId(id); }

    function trackOf(kind) {
      if (!S.doc) return null;
      for (var i = 0; i < S.doc.tracks.length; i++) if (S.doc.tracks[i].kind === kind) return S.doc.tracks[i];
      return null;
    }
    function specOf(kind) {
      for (var i = 0; i < TRACK_SPECS.length; i++) if (TRACK_SPECS[i].kind === kind) return TRACK_SPECS[i];
      return TRACK_SPECS[0];
    }
    function findSelected() {
      if (!S.sel || !S.doc) return null;
      var tr = trackOf(S.sel.trackKind);
      if (!tr) return null;
      var spec = specOf(tr.kind);
      var arr = spec.isCurve ? tr.keys : tr.events;
      for (var i = 0; i < arr.length; i++) {
        if (arr[i].id === S.sel.itemId) return { track: tr, spec: spec, item: arr[i], index: i };
      }
      return null;
    }

    function checkpoint() {
      if (!S.doc) return;
      S.undo.push(JSON.stringify(S.doc));
      if (S.undo.length > HISTORY_LIMIT) S.undo.shift();
      S.redo = [];
    }
    function markDirty() {
      S.dirty = true;
      renderDocSelect();
      renderStrip();
    }
    function undo() {
      if (!S.undo.length) return false;
      S.redo.push(JSON.stringify(S.doc));
      S.doc = JSON.parse(S.undo.pop());
      S.dirty = true;
      if (S.sel && !findSelected()) S.sel = null;
      renderAll();
      pushInspector();
      return true;
    }
    function redo() {
      if (!S.redo.length) return false;
      S.undo.push(JSON.stringify(S.doc));
      S.doc = JSON.parse(S.undo.pop());
      S.dirty = true;
      if (S.sel && !findSelected()) S.sel = null;
      renderAll();
      pushInspector();
      return true;
    }

    /* ---------------- 3D Viewport Frame Sync ---------------- */
    function notifyViewportFrame() {
      if (!S.doc) return;
      var nf = S.doc.num_frames || 60;
      var f = clamp(Math.round(S.playhead), 0, Math.max(0, nf - 1));
      var ap = S.doc.anim_path || S.doc.anim || '';
      if (window.DoomforgeViewport && typeof window.DoomforgeViewport.setPreviewFrame === 'function') {
        try { window.DoomforgeViewport.setPreviewFrame(f, nf, ap); } catch (e) {}
      }
    }

    function setPlayhead(frame, syncViewport) {
      if (!S.doc) return;
      var nf = S.doc.num_frames || 60;
      S.playhead = clamp(Math.round(frame), 0, Math.max(0, nf - 1));
      updatePlayheadDom();
      if (syncViewport !== false) notifyViewportFrame();
    }

    function setPlaying(on) {
      var next = !!on;
      if (S.playing === next) return;
      S.playing = next;
      if (els.btnPlay) {
        els.btnPlay.innerHTML = icon(S.playing ? 'pause' : 'play');
        els.btnPlay.setAttribute('aria-pressed', S.playing ? 'true' : 'false');
        els.btnPlay.classList.toggle('active', S.playing);
      }
      if (S.playing) {
        S.lastTickMs = performance.now();
        S.playAccum = 0;
        var step = function (now) {
          if (!S.playing || !S.doc) { S.rafId = 0; return; }
          var dt = Math.min(0.1, Math.max(0, (now - S.lastTickMs) * 0.001));
          S.lastTickMs = now;
          S.playAccum += dt * (S.doc.fps || 60);
          if (S.playAccum >= 1) {
            var adv = Math.floor(S.playAccum);
            S.playAccum -= adv;
            var maxPlay = Math.max(1, safeMaxFrame(S.doc.num_frames) + 1);
            setPlayhead((S.playhead + adv) % (maxPlay + 1), true);
          }
          S.rafId = requestAnimationFrame(step);
        };
        S.rafId = requestAnimationFrame(step);
      } else if (S.rafId) {
        cancelAnimationFrame(S.rafId);
        S.rafId = 0;
      }
    }

    /* ---------------- Coordinate conversions ---------------- */
    function frameToPct(frame) {
      var nf = Math.max(2, (S.doc && S.doc.num_frames) || 60);
      return clamp((frame / (nf - 1)) * 100, 0, 100);
    }
    function clientXToFrame(clientX, laneEl, clampToSafe) {
      var rect = laneEl.getBoundingClientRect();
      var w = Math.max(1, rect.width);
      var u = clamp((clientX - rect.left) / w, 0, 1);
      var nf = Math.max(2, (S.doc && S.doc.num_frames) || 60);
      var raw = Math.round(u * (nf - 1));
      return clampToSafe ? clampSafeFrame(raw, nf) : clamp(raw, 0, nf - 1);
    }
    function curveMax() {
      var tr = trackOf('renderparm_curve');
      var m = CURVE_MAX_DEFAULT;
      if (tr && tr.keys) {
        tr.keys.forEach(function (k) { if (k.value > m) m = Math.ceil(k.value * 2) / 2; });
      }
      return Math.max(1.0, m);
    }
    function evalCurveAt(frame) {
      var tr = trackOf('renderparm_curve');
      if (!tr || !tr.keys || !tr.keys.length) return 1.0;
      var ks = tr.keys;
      if (frame <= ks[0].frame) return ks[0].value;
      if (frame >= ks[ks.length - 1].frame) return ks[ks.length - 1].value;
      for (var i = 0; i < ks.length - 1; i++) {
        var a = ks[i], b = ks[i + 1];
        if (frame >= a.frame && frame <= b.frame) {
          var span = Math.max(1, b.frame - a.frame);
          var t = (frame - a.frame) / span;
          return a.value + (b.value - a.value) * t;
        }
      }
      return ks[ks.length - 1].value;
    }

    /* ---------------- Rendering ---------------- */
    function renderDocSelect() {
      var sel = els.docSelect;
      if (!sel) return;
      var h = '';
      if (S.doc && (S.unsaved || !S.relPath)) {
        h += '<option value="__current__">' + esc(baseName(S.relPath) || S.doc.name || 'untitled') + (S.dirty ? ' *' : ' (starter)') + '</option>';
      }
      if (S.subjectClips && S.subjectClips.length) {
        h += '<optgroup label="Animation Clips">';
        S.subjectClips.forEach(function (c, idx) {
          var evCnt = (c.events && c.events.length) ? (' (' + c.events.length + ' ev)') : '';
          h += '<option value="clip:' + idx + '">' + esc(c.alias) + ' [' + (c.numFrames || 0) + 'f]' + evCnt + '</option>';
        });
        h += '</optgroup>';
      }
      if (S.docs.length) {
        h += '<optgroup label="Mod Timelines">';
        S.docs.forEach(function (rel) {
          if (S.unsaved && rel === S.relPath) return;
          var isCur = (!S.unsaved && S.relPath === rel);
          h += '<option value="' + esc(rel) + '"' + (isCur ? ' selected' : '') + '>' + esc(baseName(rel)) + (isCur && S.dirty ? ' *' : '') + '</option>';
        });
        h += '</optgroup>';
      }
      if (!S.doc && !S.subjectClips.length && !S.docs.length) {
        h += '<option value="__none__" selected>Select a clip or template...</option>';
      }
      h += '<optgroup label="Starter Templates">';
      TEMPLATES.forEach(function (t) {
        h += '<option value="tpl:' + t.id + '">New: ' + esc(t.label) + '</option>';
      });
      h += '</optgroup>';
      sel.innerHTML = h;
      if (!S.unsaved && S.relPath && S.docs.indexOf(S.relPath) >= 0) sel.value = S.relPath;
      else sel.selectedIndex = 0;
    }

    function loadClipFromSubject(clip) {
      if (!clip) return;
      var nf = Math.max(4, parseInt(clip.numFrames, 10) || 60);
      var fps = parseInt(clip.fps, 10) === 30 ? 30 : 60;
      var slug = slugify(clip.alias || 'clip');
      var tracks = [
        { id: 'sound', kind: 'sound', events: [] },
        { id: 'fx', kind: 'fx', events: [] },
        { id: 'hit_window', kind: 'hit_window', events: [] },
        { id: 'weapon_sync', kind: 'weapon_sync', events: [] },
        { id: 'renderparm_curve', kind: 'renderparm_curve', parm: 'emissiveScale', keys: [] }
      ];
      var seq = 1;
      (clip.events || []).forEach(function (ev) {
        var cmd = String(ev.cmd || 'ae_default');
        var arg = String(ev.arg || cmd);
        var f = clampSafeFrame(ev.frame || 0, nf);
        if (cmd === 'ae_sound' || cmd === 'ae_playSound') {
          tracks[0].events.push({ id: 'ev' + (seq++), frame: f, value: arg, params: {} });
        } else if (cmd === 'ae_startFX' || cmd === 'ae_stopFX' || cmd === 'ae_fx') {
          tracks[1].events.push({ id: 'ev' + (seq++), frame: f, value: arg, params: {} });
        } else if (cmd === 'ae_meleeAttack' || cmd === 'ae_meleeStart') {
          tracks[2].events.push({ id: 'ev' + (seq++), frame: f, end_frame: clamp(f + 6, f, safeMaxFrame(nf)), value: arg, params: {} });
        } else if (cmd === 'ae_goreEnableByName') {
          tracks[3].events.push({ id: 'ev' + (seq++), frame: f, value: arg, sub_kind: 'gore_vis', params: {} });
        } else {
          var disp = arg ? (cmd + ' ' + arg) : cmd;
          tracks[3].events.push({ id: 'ev' + (seq++), frame: f, value: disp, sub_kind: 'weapon_sync', params: {} });
        }
      });
      var doc = {
        format: 'doomforge.timeline/1',
        name: slug,
        template: 'clip',
        fps: fps,
        num_frames: nf,
        anim: clip.alias || slug,
        anim_path: clip.animPath || '',
        target_decl: S.subjectMd6Decl || '',
        tracks: tracks
      };
      loadLocalDoc(doc, '.studio/timelines/' + slug + '.timeline.json', true);
      notifyViewportFrame();
    }

    function renderToolbar() {
      if (!S.doc) return;
      if (els.fpsSelect) els.fpsSelect.value = String(S.doc.fps || 60);
      if (els.framesInput && document.activeElement !== els.framesInput) {
        els.framesInput.value = String(S.doc.num_frames || 60);
      }
      if (els.btnApply) {
        els.btnApply.disabled = S.compiling;
        els.btnApply.textContent = S.compiling ? 'Applying...' : 'Apply to Decl';
      }
      updatePlayheadDom();
    }

    function updatePlayheadDom() {
      if (!S.doc) return;
      var nf = S.doc.num_frames || 60;
      if (els.frameReadout) {
        els.frameReadout.textContent = 'Frame ' + S.playhead + ' / ' + nf;
      }
      var pct = frameToPct(S.playhead) + '%';
      if (els.playheadLine) els.playheadLine.style.left = pct;
      if (els.rulerHead) els.rulerHead.style.left = pct;
      var inUnsafe = S.playhead > safeMaxFrame(nf);
      if (els.frameReadout) els.frameReadout.classList.toggle('warn', inUnsafe);
    }

    function renderRuler() {
      if (!els.rulerLane || !S.doc) return;
      var nf = S.doc.num_frames || 60;
      var safeMax = safeMaxFrame(nf);
      var safePct = frameToPct(safeMax);
      var step = nf <= 24 ? 2 : (nf <= 64 ? 5 : (nf <= 140 ? 10 : 20));
      var minGap = Math.max(2, Math.round(step * 0.7));
      var h = '<div class="dft-blend-zone" style="left:' + safePct.toFixed(2) + '%;right:0" title="Final frame ' + (nf - 1) + ' is reserved for animation blend-out; events clamp to <= ' + safeMax + '"></div>';
      for (var f = 0; f < nf; f++) {
        var isStep = (f === 0 || f % step === 0);
        var isSafe = (f === safeMax);
        var isEnd = (f === nf - 1);
        var major = isStep || isSafe || isEnd;
        var showLabel = isSafe || (isStep && Math.abs(f - safeMax) >= minGap);
        if (!major && nf > 90 && f % 2 !== 0) continue;
        var pct = frameToPct(f);
        h += '<span class="dft-tick' + (major ? ' major' : '') + (isEnd ? ' unsafe' : '') + (isSafe ? ' safe-end' : '') + '" style="left:' + pct.toFixed(3) + '%">' +
          (showLabel ? '<span class="dft-tick-num">' + f + '</span>' : '') + '</span>';
      }
      h += '<span class="dft-ruler-head" id="dftRulerHead" style="left:' + frameToPct(S.playhead).toFixed(3) + '%"></span>';
      els.rulerLane.innerHTML = h;
      els.rulerHead = $('dftRulerHead');
    }

    function renderTracks() {
      if (!els.tracksHost || !S.doc) return;
      var nf = S.doc.num_frames || 60;
      var safeMax = safeMaxFrame(nf);
      var safePct = frameToPct(safeMax);
      var h = '';

      TRACK_SPECS.forEach(function (spec) {
        var tr = trackOf(spec.kind);
        var count = spec.isCurve ? ((tr && tr.keys) ? tr.keys.length : 0) : ((tr && tr.events) ? tr.events.length : 0);
        h += '<div class="dft-track' + (spec.isCurve ? ' dft-track-curve' : '') + '" data-track="' + spec.kind + '">';
        h += '<div class="dft-track-hdr">' +
          '<span class="df-ticon ' + spec.ab + ' tone-' + spec.tone + '">' + icon(spec.icon) + '</span>' +
          '<span class="dft-track-name" title="' + esc(spec.label) + '">' + esc(spec.label) + '</span>' +
          '<span class="dft-track-cnt">' + count + '</span>' +
          '<button type="button" class="df-icon-btn dft-track-add" data-add-track="' + spec.kind + '" title="Add event at playhead" aria-label="Add ' + esc(spec.label) + ' event">' + icon('plus') + '</button>' +
          '</div>';
        h += '<div class="dft-track-lane" data-lane="' + spec.kind + '">';
        h += '<div class="dft-blend-zone" style="left:' + safePct.toFixed(2) + '%;right:0" title="Blend-out safe clamp <= ' + safeMax + '"></div>';

        if (spec.isCurve && tr) {
          var cMax = curveMax();
          var ks = tr.keys || [];
          var pts = [];
          if (ks.length) {
            pts.push({ x: 0, y: (1 - clamp(ks[0].value / cMax, 0, 1)) * 100 });
            ks.forEach(function (k) {
              pts.push({ x: frameToPct(k.frame), y: (1 - clamp(k.value / cMax, 0, 1)) * 100 });
            });
            pts.push({ x: safePct, y: (1 - clamp(ks[ks.length - 1].value / cMax, 0, 1)) * 100 });
          }
          var poly = pts.map(function (p) { return p.x.toFixed(2) + ',' + p.y.toFixed(2); }).join(' ');
          var area = pts.length ? ('0,100 ' + poly + ' ' + safePct.toFixed(2) + ',100') : '';
          h += '<svg class="dft-curve-svg" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">' +
            '<line class="dft-curve-ref" x1="0" y1="' + ((1 - 1 / cMax) * 100).toFixed(1) + '" x2="100" y2="' + ((1 - 1 / cMax) * 100).toFixed(1) + '"></line>' +
            (area ? '<polygon class="dft-curve-fill" points="' + area + '"></polygon>' : '') +
            (poly ? '<polyline class="dft-curve-line" points="' + poly + '" vector-effect="non-scaling-stroke"></polyline>' : '') +
            '</svg>';
          h += '<span class="dft-curve-parm mono">' + esc(tr.parm || 'emissiveScale') + ' [0..' + cMax.toFixed(1) + ']</span>';
          ks.forEach(function (k) {
            var isSel = S.sel && S.sel.trackKind === spec.kind && S.sel.itemId === k.id;
            var left = frameToPct(k.frame);
            var top = (1 - clamp(k.value / cMax, 0, 1)) * 100;
            h += '<button type="button" class="dft-key dft-curve-key tone-' + spec.tone + (isSel ? ' selected' : '') +
              '" data-item="' + esc(k.id) + '" data-track="' + spec.kind +
              '" style="left:' + left.toFixed(3) + '%;top:' + top.toFixed(2) + '%" title="Frame ' + k.frame + ': ' + k.value.toFixed(2) + '"></button>';
          });
        } else if (spec.isRange && tr) {
          (tr.events || []).forEach(function (ev) {
            var isSel = S.sel && S.sel.trackKind === spec.kind && S.sel.itemId === ev.id;
            var lPct = frameToPct(ev.frame);
            var rPct = frameToPct(Math.max(ev.frame, ev.end_frame !== undefined ? ev.end_frame : ev.frame));
            var wPct = Math.max(1.4, rPct - lPct);
            var shortLbl = ev.value.slice(ev.value.lastIndexOf('/') + 1);
            h += '<div class="dft-range tone-' + spec.tone + (isSel ? ' selected' : '') + '" data-item="' + esc(ev.id) + '" data-track="' + spec.kind +
              '" style="left:' + lPct.toFixed(3) + '%;width:' + wPct.toFixed(3) + '%" title="' + esc(ev.value + ' [' + ev.frame + '..' + ev.end_frame + ']') + '">' +
              '<span class="dft-range-grip dft-grip-l" data-grip="start"></span>' +
              '<span class="dft-range-lbl">' + esc(shortLbl) + ' <span class="dft-range-span">[' + ev.frame + '..' + ev.end_frame + ']</span></span>' +
              '<span class="dft-range-grip dft-grip-r" data-grip="end"></span>' +
              '</div>';
          });
        } else if (tr) {
          (tr.events || []).forEach(function (ev) {
            var isSel = S.sel && S.sel.trackKind === spec.kind && S.sel.itemId === ev.id;
            var left = frameToPct(ev.frame);
            var shortLbl = ev.value.slice(ev.value.lastIndexOf('/') + 1);
            h += '<button type="button" class="dft-key tone-' + spec.tone + (isSel ? ' selected' : '') +
              '" data-item="' + esc(ev.id) + '" data-track="' + spec.kind +
              '" style="left:' + left.toFixed(3) + '%" title="Frame ' + ev.frame + ': ' + esc(ev.value) + '">' +
              '<span class="dft-key-diamond"></span><span class="dft-key-tag">' + esc(shortLbl) + '</span></button>';
          });
        }

        h += '</div></div>';
      });

      h += '<div class="dft-playhead-overlay" aria-hidden="true"><span class="dft-playhead-line" id="dftPlayheadLine" style="left:' + frameToPct(S.playhead).toFixed(3) + '%"></span></div>';
      els.tracksHost.innerHTML = h;
      els.playheadLine = $('dftPlayheadLine');
    }

    function renderStrip() {
      if (!els.strip || !S.doc) return;
      var nf = S.doc.num_frames || 60;
      var safeMax = safeMaxFrame(nf);
      var hit = findSelected();
      if (hit) {
        var desc = hit.spec.isCurve
          ? ('Frame ' + hit.item.frame + '  val ' + hit.item.value.toFixed(2) + ' (' + (hit.track.parm || 'emissiveScale') + ')')
          : (hit.spec.isRange
            ? ('Frames [' + hit.item.frame + '..' + hit.item.end_frame + ']  ' + hit.item.value)
            : ('Frame ' + hit.item.frame + '  ' + hit.item.value));
        els.strip.innerHTML =
          '<span class="df-ticon ' + hit.spec.ab + ' tone-' + hit.spec.tone + '">' + icon(hit.spec.icon) + '</span>' +
          '<span class="vs-strip-title">' + esc(hit.spec.label) + '</span>' +
          '<span class="vs-strip-muted vs-strip-doc mono">' + esc(desc) + '</span>' +
          '<span class="dft-clamp-note">Blend-out safe clamp &lt;= ' + safeMax + '</span>' +
          '<button type="button" class="btn st-btn small" data-dft-act="props">Properties</button>' +
          '<button type="button" class="btn st-btn small" data-dft-act="del">Delete</button>';
        return;
      }
      var curVal = evalCurveAt(S.playhead);
      els.strip.innerHTML =
        '<span class="vs-strip-muted">Anim <b class="mono">' + esc(S.doc.anim || 'reload') + '</b></span>' +
        '<span class="vs-strip-path mono" title="Target declaration">' + esc(S.doc.target_decl || '(select target .decl in Properties)') + '</span>' +
        '<span class="dft-clamp-note" title="Final frame ' + (nf - 1) + ' is reserved for engine blend-out">Blend-out safe clamp &lt;= ' + safeMax + '</span>' +
        '<span class="vs-strip-state">Parm ' + curVal.toFixed(2) + (S.lastClamped > 0 ? ' - ' + S.lastClamped + ' clamped' : '') + '</span>' +
        '<button type="button" class="btn st-btn small" data-dft-act="props">Properties</button>';
    }

    function renderAll() {
      if (!els.root) return;
      renderDocSelect();
      if (!S.doc) {
        if (els.frameReadout) els.frameReadout.textContent = 'No clip';
        if (els.btnPlay) els.btnPlay.disabled = true;
        if (els.btnApply) els.btnApply.disabled = true;
        if (els.btnAdd) els.btnAdd.disabled = true;
        if (els.rulerLane) els.rulerLane.innerHTML = '';
        if (els.tracksHost) {
          var eh = '<div class="list-empty" style="padding:20px 18px;text-align:left;display:flex;flex-direction:column;gap:10px;">' +
            '<div style="color:var(--text);font-weight:600;">Select an animation clip to inspect or author frame events</div>' +
            '<div style="color:var(--muted);font-size:12px;max-width:640px;">Real DOOM 2016 timelines bind directly to a rig\'s .bmd6anim clips and emit frame-clamped ae_* events into its .md6.decl (never overwriting unrelated clips).</div>';
          if (S.subjectClips && S.subjectClips.length) {
            eh += '<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:4px;">';
            S.subjectClips.slice(0, 24).forEach(function (c, idx) {
              eh += '<button type="button" class="btn st-btn small" data-dft-clip="' + idx + '">' +
                esc(c.alias) + ' <span class="mono" style="opacity:0.7;">' + (c.numFrames || 0) + 'f</span></button>';
            });
            eh += '</div>';
          } else {
            eh += '<div style="color:var(--muted);font-size:11.5px;">Open an actor, weapon, .md6.decl, or .bmd6anim file in Explorer to list its clips, or pick a template from the dropdown above.</div>';
          }
          eh += '</div>';
          els.tracksHost.innerHTML = eh;
        }
        if (els.strip) {
          els.strip.innerHTML = '<span class="vs-strip-muted">' +
            (S.subjectMd6Decl ? ('Target rig: <span class="mono">' + esc(S.subjectMd6Decl) + '</span>') : 'No timeline open') +
            '</span>';
        }
        return;
      }
      if (els.btnPlay) els.btnPlay.disabled = false;
      if (els.btnAdd) els.btnAdd.disabled = false;
      renderToolbar();
      renderRuler();
      renderTracks();
      renderStrip();
      updatePlayheadDom();
    }

    /* ---------------- Properties Inspector Integration ---------------- */
    var TL_CATS = [
      { id: 'event', label: 'Selected Keyframe / Event', icon: 'clock', tone: 'gold' },
      { id: 'params', label: 'Event Parameters', icon: 'sliders', tone: 'blue' },
      { id: 'timeline', label: 'Timeline & Target Decl', icon: 'film', tone: 'teal' }
    ];

    function inspectorSpec() {
      if (!S.doc) return null;
      var fields = [];
      var nf = S.doc.num_frames || 60;
      var safeMax = safeMaxFrame(nf);
      var hit = findSelected();
      var title = baseName(S.relPath) || S.doc.name || 'Timeline';
      var ic = 'clock', tone = 'gold';

      if (hit) {
        title = hit.spec.label;
        ic = hit.spec.icon;
        tone = hit.spec.tone;
        fields.push({ key: 'ev.frame', label: hit.spec.isRange ? 'Start frame' : 'Frame', value: String(hit.item.frame), kind: 'number', cat: 'event', hint: '0 .. ' + safeMax + ' (blend-out safe)' });
        if (hit.spec.isRange) {
          fields.push({ key: 'ev.end_frame', label: 'End frame', value: String(hit.item.end_frame), kind: 'number', cat: 'event', hint: hit.item.frame + ' .. ' + safeMax });
        }
        if (hit.spec.isCurve) {
          fields.push({ key: 'ev.value', label: 'Curve value', value: String(hit.item.value), kind: 'number', cat: 'event', hint: '0.0 .. 4.0+' });
          fields.push({ key: 'tr.parm', label: 'Render parm', value: String(hit.track.parm || 'emissiveScale'), kind: 'string', cat: 'event' });
        } else {
          fields.push({ key: 'ev.value', label: hit.spec.kind === 'sound' ? 'Sound event' : (hit.spec.kind === 'fx' ? 'FX decl' : 'Event tag'), value: String(hit.item.value || ''), kind: 'string', cat: 'event' });
          if (hit.spec.kind === 'weapon_sync') {
            fields.push({ key: 'ev.sub_kind', label: 'Channel', value: hit.item.sub_kind || 'weapon_sync', options: [
              { value: 'weapon_sync', label: 'Weapon sync (ae_*)' },
              { value: 'gore_vis', label: 'Gore visibility / wound' }
            ], cat: 'event' });
          }
          var pObj = hit.item.params || {};
          Object.keys(pObj).forEach(function (pk) {
            var pv = pObj[pk];
            var pkKind = typeof pv === 'boolean' ? 'bool' : (typeof pv === 'number' ? 'number' : 'string');
            fields.push({ key: 'param.' + pk, label: pk, value: String(pv), kind: pkKind, cat: 'params' });
          });
          fields.push({ key: 'param_socket', label: 'Socket / joint', value: String(pObj.socket || pObj.joint || ''), kind: 'string', cat: 'params', hint: 'e.g. muzzle, fx_hand_r, head_weakpoint' });
        }
      }

      var declOpts = host.getDeclFiles ? host.getDeclFiles() : [];
      fields.push({ key: 'tl.name', label: 'Timeline name', value: S.doc.name || '', kind: 'string', cat: 'timeline' });
      fields.push({ key: 'tl.anim', label: 'Animation clip', value: S.doc.anim || '', kind: 'string', cat: 'timeline' });
      if (declOpts.length) {
        fields.push({ key: 'tl.target_decl', label: 'Target .decl', value: S.doc.target_decl || '', options: declOpts, cat: 'timeline', hint: 'Patched via 3-way comment-preserving CST merge' });
      } else {
        fields.push({ key: 'tl.target_decl', label: 'Target .decl', value: S.doc.target_decl || '', kind: 'string', cat: 'timeline' });
      }
      fields.push({ key: 'tl.fps', label: 'Frame rate (FPS)', value: String(S.doc.fps || 60), options: ['30', '60'], cat: 'timeline' });
      fields.push({ key: 'tl.num_frames', label: 'Total frames', value: String(nf), kind: 'number', cat: 'timeline', hint: 'Safe clamp <= ' + safeMax });

      return {
        owner: 'timeline',
        title: title,
        icon: ic,
        tone: tone,
        fields: fields,
        categories: TL_CATS,
        onCommit: function (key, val) {
          if (!S.doc) return;
          checkpoint();
          var curHit = findSelected();
          if (key === 'tl.name') S.doc.name = slugify(val);
          else if (key === 'tl.anim') S.doc.anim = val.trim();
          else if (key === 'tl.target_decl') S.doc.target_decl = val.trim();
          else if (key === 'tl.fps') S.doc.fps = parseInt(val, 10) === 30 ? 30 : 60;
          else if (key === 'tl.num_frames') setNumFrames(parseInt(val, 10) || 60, true);
          else if (curHit) {
            if (key === 'ev.frame') {
              curHit.item.frame = clampSafeFrame(val, S.doc.num_frames);
              if (curHit.spec.isRange && curHit.item.end_frame < curHit.item.frame) curHit.item.end_frame = curHit.item.frame;
            } else if (key === 'ev.end_frame' && curHit.spec.isRange) {
              curHit.item.end_frame = clamp(clampSafeFrame(val, S.doc.num_frames), curHit.item.frame, safeMaxFrame(S.doc.num_frames));
            } else if (key === 'ev.value') {
              if (curHit.spec.isCurve) curHit.item.value = Math.max(0, Number(val) || 0);
              else curHit.item.value = val;
            } else if (key === 'tr.parm') {
              curHit.track.parm = val.trim() || 'emissiveScale';
            } else if (key === 'ev.sub_kind') {
              curHit.item.sub_kind = val === 'gore_vis' ? 'gore_vis' : 'weapon_sync';
            } else if (key === 'param_socket') {
              if (!curHit.item.params) curHit.item.params = {};
              if (val.trim()) curHit.item.params.socket = val.trim();
              else { delete curHit.item.params.socket; delete curHit.item.params.joint; }
            } else if (key.indexOf('param.') === 0) {
              var pk = key.slice(6);
              if (!curHit.item.params) curHit.item.params = {};
              var orig = curHit.item.params[pk];
              if (typeof orig === 'boolean') curHit.item.params[pk] = (val === 'true' || val === 'yes');
              else if (typeof orig === 'number') curHit.item.params[pk] = Number(val) || 0;
              else curHit.item.params[pk] = val;
            }
            if (curHit.spec.isCurve) curHit.track.keys.sort(function (a, b) { return a.frame - b.frame; });
          }
          markDirty();
          renderAll();
          pushInspector();
        }
      };
    }

    function pushInspector() {
      if (!S.active && !host.isInspectorOwner('timeline')) return;
      host.setInspector(inspectorSpec());
    }

    /* ---------------- Mutations ---------------- */
    function setNumFrames(nextFrames, skipCheckpoint) {
      if (!S.doc) return;
      var nf = clamp(parseInt(nextFrames, 10) || 60, 4, 600);
      if (nf === S.doc.num_frames) return;
      if (!skipCheckpoint) checkpoint();
      S.doc.num_frames = nf;
      var maxSafe = safeMaxFrame(nf);
      var clamped = 0;
      S.doc.tracks.forEach(function (t) {
        if (Array.isArray(t.keys)) {
          t.keys.forEach(function (k) { if (k.frame > maxSafe) { k.frame = maxSafe; clamped++; } });
        }
        if (Array.isArray(t.events)) {
          t.events.forEach(function (e) {
            if (e.frame > maxSafe) { e.frame = maxSafe; clamped++; }
            if (e.end_frame !== undefined && e.end_frame > maxSafe) { e.end_frame = Math.max(e.frame, maxSafe); clamped++; }
          });
        }
      });
      S.lastClamped = clamped;
      if (S.playhead >= nf) S.playhead = nf - 1;
      markDirty();
      renderAll();
      notifyViewportFrame();
    }

    function nextItemId(prefix) {
      var max = 0;
      if (S.doc) {
        S.doc.tracks.forEach(function (t) {
          (t.events || []).concat(t.keys || []).forEach(function (it) {
            var m = new RegExp('^' + prefix + '(\\d+)$').exec(String(it.id || ''));
            if (m) max = Math.max(max, parseInt(m[1], 10));
          });
        });
      }
      return prefix + (max + 1);
    }

    function addEventToTrack(trackKind, atFrame, optValue) {
      if (!S.doc) return null;
      var tr = trackOf(trackKind);
      var spec = specOf(trackKind);
      if (!tr) return null;
      checkpoint();
      var f = clampSafeFrame(atFrame !== undefined ? atFrame : S.playhead, S.doc.num_frames);
      var id;
      if (spec.isCurve) {
        id = nextItemId('k');
        var val = typeof optValue === 'number' ? optValue : Math.round(evalCurveAt(f) * 100) / 100;
        tr.keys = (tr.keys || []).filter(function (k) { return k.frame !== f; });
        tr.keys.push({ id: id, frame: f, value: clamp(val, 0, 8) });
        tr.keys.sort(function (a, b) { return a.frame - b.frame; });
      } else {
        id = nextItemId('ev');
        var ev = {
          id: id,
          frame: f,
          value: typeof optValue === 'string' && optValue ? optValue : spec.defVal,
          params: {}
        };
        if (spec.isRange) {
          ev.end_frame = clamp(f + 8, f, safeMaxFrame(S.doc.num_frames));
        }
        if (spec.kind === 'weapon_sync') ev.sub_kind = 'weapon_sync';
        tr.events.push(ev);
        tr.events.sort(function (a, b) { return a.frame - b.frame; });
      }
      S.sel = { trackKind: trackKind, itemId: id };
      markDirty();
      renderAll();
      pushInspector();
      return id;
    }

    function deleteSelected() {
      var hit = findSelected();
      if (!hit) return false;
      checkpoint();
      if (hit.spec.isCurve) hit.track.keys.splice(hit.index, 1);
      else hit.track.events.splice(hit.index, 1);
      S.sel = null;
      markDirty();
      renderAll();
      pushInspector();
      return true;
    }

    /* ---------------- Apply / Compile via vscriptSaveCompile ---------------- */
    function applyToDecl() {
      if (!S.doc) return;
      if (!S.relPath) {
        S.relPath = '.studio/timelines/' + slugify(S.doc.name || 'weapon_reload') + '.timeline.json';
      }
      if (!S.doc.target_decl && host.getDeclFiles) {
        var decls = host.getDeclFiles();
        if (decls.length) S.doc.target_decl = decls[0];
      }
      S.compiling = true;
      S.compileStarted = Date.now();
      renderToolbar();
      host.post({
        cmd: 'vscriptSaveCompile',
        relPath: S.relPath,
        content: serializeTimelineDoc(S.doc)
      });
      host.logOutput('Applying timeline ' + S.relPath + ' -> ' + (S.doc.target_decl || 'target decl') + '...', '');
      var started = S.compileStarted;
      setTimeout(function () {
        if (S.compiling && S.compileStarted === started) {
          S.compiling = false;
          renderToolbar();
        }
      }, 12000);
    }

    function createFromTemplate(templateId) {
      var tpl = TEMPLATES[0];
      for (var i = 0; i < TEMPLATES.length; i++) if (TEMPLATES[i].id === templateId) tpl = TEMPLATES[i];
      var base = slugify(tpl.id);
      var name = base, k = 2;
      while (S.docs.some(function (r) { return baseName(r) === name; })) { name = base + '_' + k; k++; }
      var targetDecl = '';
      if (host.getDeclFiles) {
        var decls = host.getDeclFiles();
        var openRel = host.getOpenRelPath ? host.getOpenRelPath() : '';
        if (/\.decl$/i.test(openRel)) targetDecl = openRel;
        else if (decls.length) targetDecl = decls[0];
      }
      var relPath = '.studio/timelines/' + name + '.timeline.json';
      if (S.pendingInit) clearTimeout(S.pendingInit.timer);
      S.pendingInit = { name: name, templateId: tpl.id, targetDecl: targetDecl, relPath: relPath, timer: 0 };
      host.post({ cmd: 'vscriptInitDoc', docKind: 'timeline', name: name, templateId: tpl.id, targetDecl: targetDecl });
      S.pendingInit.timer = setTimeout(function () {
        if (!S.pendingInit) return;
        var p = S.pendingInit;
        S.pendingInit = null;
        loadLocalDoc(buildStarterTemplate(p.templateId, p.name, p.targetDecl), p.relPath, true);
      }, 1800);
    }

    function loadLocalDoc(doc, relPath, unsaved) {
      setPlaying(false);
      S.lastClamped = normalizeDoc(doc);
      if ((!doc.target_decl || !host.hasFile(doc.target_decl)) && host.getDeclFiles) {
        var decls = host.getDeclFiles();
        if (decls.length && (!doc.target_decl || unsaved)) doc.target_decl = decls[0];
      }
      S.doc = doc;
      S.relPath = relPath || ('.studio/timelines/' + slugify(doc.name) + '.timeline.json');
      S.unsaved = !!unsaved;
      S.dirty = !!unsaved;
      S.undo = [];
      S.redo = [];
      S.sel = null;
      S.playhead = clamp(S.playhead, 0, Math.max(0, doc.num_frames - 1));
      renderAll();
      pushInspector();
    }

    /* ---------------- Pointer Interaction ---------------- */
    function closeAddMenu() {
      if (!els.addMenu) return;
      els.addMenu.hidden = true;
      S.addMenuOpen = false;
      if (els.btnAdd) els.btnAdd.setAttribute('aria-expanded', 'false');
    }

    function onPointerDown(e) {
      if (!S.doc || e.button !== 0) return;
      closeAddMenu();

      /* 1. Ruler playhead scrub */
      var ruler = e.target.closest('#dftRulerLane');
      if (ruler) {
        e.preventDefault();
        setPlaying(false);
        setPlayhead(clientXToFrame(e.clientX, ruler, false), true);
        drag = { kind: 'scrub', lane: ruler };
        return;
      }

      /* 2. Add button on track header */
      var addTrackBtn = e.target.closest('[data-add-track]');
      if (addTrackBtn) {
        e.preventDefault();
        addEventToTrack(addTrackBtn.getAttribute('data-add-track'), S.playhead);
        return;
      }

      /* 3. Keyframe / Range bar drag */
      var itemEl = e.target.closest('[data-item]');
      if (itemEl) {
        e.preventDefault();
        var trackKind = itemEl.getAttribute('data-track');
        var itemId = itemEl.getAttribute('data-item');
        S.sel = { trackKind: trackKind, itemId: itemId };
        var hit = findSelected();
        if (!hit) return;
        var laneEl = itemEl.closest('[data-lane]');
        var gripEl = e.target.closest('[data-grip]');
        drag = {
          kind: hit.spec.isCurve ? 'curve' : (hit.spec.isRange ? (gripEl ? ('range-' + gripEl.getAttribute('data-grip')) : 'range-move') : 'key'),
          lane: laneEl,
          trackKind: trackKind,
          itemId: itemId,
          startX: e.clientX,
          origFrame: hit.item.frame,
          origEnd: hit.item.end_frame,
          span: hit.spec.isRange ? (hit.item.end_frame - hit.item.frame) : 0,
          cMax: curveMax(),
          snapshot: JSON.stringify(S.doc),
          moved: false
        };
        renderTracks();
        renderStrip();
        pushInspector();
        if (els.body) els.body.focus();
        return;
      }

      /* 4. Click empty track lane -> scrub playhead & clear item selection */
      var emptyLane = e.target.closest('[data-lane]');
      if (emptyLane) {
        S.sel = null;
        setPlaying(false);
        setPlayhead(clientXToFrame(e.clientX, emptyLane, false), true);
        renderTracks();
        renderStrip();
        pushInspector();
        drag = { kind: 'scrub', lane: emptyLane };
        if (els.body) els.body.focus();
      }
    }

    function onPointerMove(e) {
      if (!drag || !S.doc) return;
      if (drag.kind === 'scrub') {
        setPlayhead(clientXToFrame(e.clientX, drag.lane, false), true);
        renderStrip();
        return;
      }
      var hit = findSelected();
      if (!hit) return;
      var maxSafe = safeMaxFrame(S.doc.num_frames);
      var f = clientXToFrame(e.clientX, drag.lane, true);

      if (drag.kind === 'key') {
        if (f !== hit.item.frame) {
          hit.item.frame = f;
          drag.moved = true;
          setPlayhead(f, true);
          renderTracks();
          renderStrip();
        }
      } else if (drag.kind === 'range-start') {
        var ns = Math.min(f, hit.item.end_frame);
        if (ns !== hit.item.frame) {
          hit.item.frame = ns;
          drag.moved = true;
          setPlayhead(ns, true);
          renderTracks();
          renderStrip();
        }
      } else if (drag.kind === 'range-end') {
        var ne = clamp(f, hit.item.frame, maxSafe);
        if (ne !== hit.item.end_frame) {
          hit.item.end_frame = ne;
          drag.moved = true;
          setPlayhead(ne, true);
          renderTracks();
          renderStrip();
        }
      } else if (drag.kind === 'range-move') {
        var rect = drag.lane.getBoundingClientRect();
        var df = Math.round(((e.clientX - drag.startX) / Math.max(1, rect.width)) * Math.max(1, S.doc.num_frames - 1));
        var nf0 = clamp(drag.origFrame + df, 0, Math.max(0, maxSafe - drag.span));
        var nf1 = clamp(nf0 + drag.span, nf0, maxSafe);
        if (nf0 !== hit.item.frame || nf1 !== hit.item.end_frame) {
          hit.item.frame = nf0;
          hit.item.end_frame = nf1;
          drag.moved = true;
          setPlayhead(nf0, true);
          renderTracks();
          renderStrip();
        }
      } else if (drag.kind === 'curve') {
        var r2 = drag.lane.getBoundingClientRect();
        var uy = 1 - clamp((e.clientY - r2.top) / Math.max(1, r2.height), 0, 1);
        var nv = Math.round(uy * drag.cMax * 100) / 100;
        if (f !== hit.item.frame || nv !== hit.item.value) {
          hit.item.frame = f;
          hit.item.value = nv;
          hit.track.keys.sort(function (a, b) { return a.frame - b.frame; });
          drag.moved = true;
          setPlayhead(f, true);
          renderTracks();
          renderStrip();
        }
      }
    }

    function onPointerUp() {
      if (!drag) return;
      var d = drag;
      drag = null;
      if (d.moved && d.snapshot) {
        S.undo.push(d.snapshot);
        if (S.undo.length > HISTORY_LIMIT) S.undo.shift();
        S.redo = [];
        markDirty();
        pushInspector();
      }
    }

    function onDblClick(e) {
      var laneEl = e.target.closest('[data-lane]');
      if (!laneEl || e.target.closest('[data-item]')) return;
      var kind = laneEl.getAttribute('data-lane');
      var f = clientXToFrame(e.clientX, laneEl, true);
      var spec = specOf(kind);
      if (spec.isCurve) {
        var r = laneEl.getBoundingClientRect();
        var uy = 1 - clamp((e.clientY - r.top) / Math.max(1, r.height), 0, 1);
        addEventToTrack(kind, f, Math.round(uy * curveMax() * 100) / 100);
      } else {
        addEventToTrack(kind, f);
      }
    }

    function onKeyDown(e) {
      var tag = (e.target && e.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
      var ctrl = e.ctrlKey || e.metaKey;
      var key = (e.key || '').toLowerCase();
      if (e.key === ' ') {
        e.preventDefault();
        setPlaying(!S.playing);
      } else if ((e.key === 'Delete' || e.key === 'Backspace') && !ctrl) {
        if (deleteSelected()) { e.preventDefault(); e.stopPropagation(); }
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        setPlaying(false);
        setPlayhead(S.playhead - (e.shiftKey ? 5 : 1), true);
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        setPlaying(false);
        setPlayhead(S.playhead + (e.shiftKey ? 5 : 1), true);
      } else if (ctrl && key === 'z' && !e.shiftKey) {
        if (undo()) { e.preventDefault(); e.stopPropagation(); }
      } else if (ctrl && (key === 'y' || (key === 'z' && e.shiftKey))) {
        if (redo()) { e.preventDefault(); e.stopPropagation(); }
      }
    }

    /* ---------------- Host Messages ---------------- */
    function onHostMessage(msg) {
      if (!msg || !msg.kind) return false;
      if (msg.kind === 'timelineSubjectInfo') {
        S.subjectPath = String(msg.subjectPath || '');
        S.subjectMd6Decl = String(msg.targetMd6Decl || '');
        S.subjectClips = Array.isArray(msg.clips) ? msg.clips : [];
        S.subjectJoints = Array.isArray(msg.joints) ? msg.joints : [];
        renderAll();
        return true;
      }
      if (msg.kind === 'vscriptDocsList') {
        S.docs = (msg.timelines || []).map(String).sort();
        if (S.relPath && !S.unsaved && S.docs.indexOf(S.relPath) < 0) S.docs.push(S.relPath);
        if (S.unsaved && !S.dirty && S.docs.length && !S.autoOpened) {
          S.autoOpened = true;
          host.post({ cmd: 'vscriptLoadDoc', relPath: S.docs[0] });
        }
        renderDocSelect();
        return false;
      }
      if (msg.kind === 'vscriptDocLoaded' && msg.docKind === 'timeline') {
        if (S.pendingInit) { clearTimeout(S.pendingInit.timer); }
        if (!msg.ok) {
          if (S.pendingInit) {
            var p = S.pendingInit;
            S.pendingInit = null;
            loadLocalDoc(buildStarterTemplate(p.templateId, p.name, p.targetDecl), p.relPath, true);
          } else {
            host.toast(msg.error || 'Could not load timeline.', 'err');
          }
          return true;
        }
        S.pendingInit = null;
        var doc = parseMaybeJson(msg.doc);
        if (!doc) return true;
        var rel = String(msg.relPath || '').replace(/\\/g, '/');
        if (rel && S.docs.indexOf(rel) < 0) { S.docs.push(rel); S.docs.sort(); }
        loadLocalDoc(doc, rel, false);
        host.logOutput('Opened timeline ' + rel, '');
        return true;
      }
      if (msg.kind === 'vscriptCompileResult' && /^\.studio\/timelines\//i.test(msg.relPath || '')) {
        S.compiling = false;
        var rep = msg.report || {};
        var diags = Array.isArray(msg.diagnostics) ? msg.diagnostics : [];
        diags.forEach(function (d) {
          host.logOutput('  ' + (d.code ? d.code + ' ' : '') + (d.message || ''), d.severity === 'error' ? 'err' : (d.severity === 'warning' ? 'warn' : ''));
        });
        if (msg.ok) {
          S.dirty = false;
          S.unsaved = false;
          S.lastClamped = rep.clamped_frame_events || 0;
          if (S.relPath && S.docs.indexOf(S.relPath) < 0) { S.docs.push(S.relPath); S.docs.sort(); }
          var outRel = msg.outPrimaryRel || S.doc.target_decl || 'target decl';
          host.logOutput('Applied timeline ' + S.relPath + ' -> ' + outRel + ' (' + (rep.marker_count || 0) + ' markers' +
            (S.lastClamped ? ', ' + S.lastClamped + ' clamped to <= numFrames - 2' : '') + ')', S.lastClamped ? 'warn' : 'ok');
          host.toast('Applied timeline to ' + outRel, S.lastClamped ? 'warn' : 'ok');
        } else {
          var first = diags[0];
          host.logOutput('Timeline apply failed' + (first ? ': ' + (first.message || '') : ''), 'err');
          host.toast('Timeline apply failed' + (first ? ': ' + (first.message || '') : ''), 'err');
        }
        renderAll();
        return true;
      }
      return false;
    }

    function ensureStarter() {
      /* Never fabricate a synthetic 60-frame Plasma Rifle starter timeline.
       * Show an honest empty state until the user opens or creates a real clip timeline. */
    }

    function activate() {
      S.active = true;
      if (!S.docsRequested) {
        S.docsRequested = true;
        host.post({ cmd: 'vscriptListDocs' });
      }
      var openRel = host.getOpenRelPath ? host.getOpenRelPath() : '';
      if (!S.subjectRequested || openRel !== S.subjectPath) {
        S.subjectRequested = true;
        S.subjectPath = openRel;
        host.post({ cmd: 'timelineInspectSubject', relPath: openRel });
      }
      renderAll();
      if (S.doc) notifyViewportFrame();
      pushInspector();
    }

    function deactivate() {
      S.active = false;
      setPlaying(false);
      closeAddMenu();
      if (window.DoomforgeViewport && typeof window.DoomforgeViewport.setPreviewFrame === 'function') {
        try { window.DoomforgeViewport.setPreviewFrame(0, 0, ''); } catch (e) {}
      }
    }

    function onProjectOpened() {
      setPlaying(false);
      S.docs = [];
      S.docsRequested = false;
      S.subjectRequested = false;
      S.subjectPath = '';
      S.subjectMd6Decl = '';
      S.subjectClips = [];
      S.subjectJoints = [];
      S.autoOpened = false;
      S.doc = null;
      S.relPath = '';
      S.undo = [];
      S.redo = [];
      S.sel = null;
      if (S.active) activate();
    }

    function mount() {
      els.root = $('paneTimeline');
      els.docSelect = $('dftDocSelect');
      els.btnPlay = $('dftBtnPlay');
      els.frameReadout = $('dftFrameReadout');
      els.fpsSelect = $('dftFpsSelect');
      els.framesInput = $('dftFramesInput');
      els.btnAdd = $('dftBtnAdd');
      els.addMenu = $('dftAddMenu');
      els.btnApply = $('dftBtnApply');
      els.body = $('dftBody');
      els.rulerLane = $('dftRulerLane');
      els.tracksHost = $('dftTracks');
      els.playheadLine = $('dftPlayheadLine');
      els.strip = $('dftStrip');
      if (!els.root || !els.body) return;

      els.addMenu.innerHTML = TRACK_SPECS.map(function (sp) {
        return '<button type="button" role="menuitem" data-add-kind="' + sp.kind + '">' +
          '<span class="df-ticon ' + sp.ab + ' tone-' + sp.tone + '">' + icon(sp.icon) + '</span>' +
          '<span>' + esc(sp.label) + '</span></button>';
      }).join('');

      els.docSelect.addEventListener('change', function () {
        var v = els.docSelect.value;
        if (!v || v === '__current__' || v === '__none__') return;
        if (v.indexOf('clip:') === 0) {
          var ci = parseInt(v.slice(5), 10);
          if (ci >= 0 && ci < S.subjectClips.length) loadClipFromSubject(S.subjectClips[ci]);
          return;
        }
        if (v.indexOf('tpl:') === 0) {
          createFromTemplate(v.slice(4));
          return;
        }
        host.post({ cmd: 'vscriptLoadDoc', relPath: v });
      });
      if (els.tracksHost) {
        els.tracksHost.addEventListener('click', function (e) {
          var cb = e.target.closest('[data-dft-clip]');
          if (!cb) return;
          var ci = parseInt(cb.getAttribute('data-dft-clip'), 10);
          if (ci >= 0 && ci < S.subjectClips.length) loadClipFromSubject(S.subjectClips[ci]);
        });
      }

      els.btnPlay.addEventListener('click', function () { setPlaying(!S.playing); });
      els.fpsSelect.addEventListener('change', function () {
        if (!S.doc) return;
        checkpoint();
        S.doc.fps = parseInt(els.fpsSelect.value, 10) === 30 ? 30 : 60;
        markDirty();
        pushInspector();
      });
      els.framesInput.addEventListener('change', function () {
        setNumFrames(parseInt(els.framesInput.value, 10) || 60, false);
        pushInspector();
      });
      els.btnAdd.addEventListener('click', function (e) {
        e.stopPropagation();
        var willOpen = els.addMenu.hidden;
        els.addMenu.hidden = !willOpen;
        S.addMenuOpen = willOpen;
        els.btnAdd.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
      });
      els.addMenu.addEventListener('click', function (e) {
        var b = e.target.closest('[data-add-kind]');
        if (!b) return;
        closeAddMenu();
        addEventToTrack(b.getAttribute('data-add-kind'), S.playhead);
      });
      document.addEventListener('mousedown', function (e) {
        if (S.addMenuOpen && els.addMenu && !els.addMenu.contains(e.target) && e.target !== els.btnAdd && !els.btnAdd.contains(e.target)) {
          closeAddMenu();
        }
      });
      els.btnApply.addEventListener('click', applyToDecl);

      els.body.addEventListener('mousedown', onPointerDown);
      els.body.addEventListener('dblclick', onDblClick);
      els.body.addEventListener('keydown', onKeyDown);
      document.addEventListener('mousemove', onPointerMove);
      document.addEventListener('mouseup', onPointerUp);

      els.strip.addEventListener('click', function (e) {
        var b = e.target.closest('[data-dft-act]');
        if (!b) return;
        var act = b.getAttribute('data-dft-act');
        if (act === 'props') { pushInspector(); host.showSubTab('properties'); }
        else if (act === 'del') deleteSelected();
      });
    }

    function getStats() {
      return {
        tracks: els.tracksHost ? els.tracksHost.querySelectorAll('.dft-track').length : 0,
        keys: els.tracksHost ? els.tracksHost.querySelectorAll('.dft-key').length : 0,
        ranges: els.tracksHost ? els.tracksHost.querySelectorAll('.dft-range').length : 0,
        numFrames: S.doc ? S.doc.num_frames : 0,
        safeMaxFrame: S.doc ? safeMaxFrame(S.doc.num_frames) : 0,
        fps: S.doc ? S.doc.fps : 0,
        playhead: S.playhead
      };
    }

    mount();

    return {
      activate: activate,
      deactivate: deactivate,
      onHostMessage: onHostMessage,
      onProjectOpened: onProjectOpened,
      undo: function () { return S.active ? undo() : false; },
      redo: function () { return S.active ? redo() : false; },
      setFrame: function (f) { setPlayhead(f, true); },
      addEvent: addEventToTrack,
      applyToDecl: applyToDecl,
      getStats: getStats,
      getDoc: function () { return S.doc ? clone(S.doc) : null; },
      isActive: function () { return S.active; }
    };
  }

  return {
    create: create,
    safeMaxFrame: safeMaxFrame,
    clampSafeFrame: clampSafeFrame,
    buildStarterTemplate: buildStarterTemplate,
    TRACK_SPECS: TRACK_SPECS,
    TEMPLATES: TEMPLATES
  };
})();
