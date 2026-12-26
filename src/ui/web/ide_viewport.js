/* ide_viewport.js -- Interactive 3D viewport controller streaming binary RGBA8 frames
 * from C++ (/api/viewport.rgba -> D3D11, supersampled studio stage, or 3D World & Terrain stage)
 * with camera view presets (Perspective, Front, Right, Top, Walk 83u Eye), 10 shading passes,
 * gizmo overlay toggles (Grid, Bounds, Wireframe, Sockets), interactive 3D spatial gizmo picking
 * & axis/plane/radius dragging, Phase 7 6-face CSG brush push-pull extrusion (snapped to
 * 8u/16u/32u/64u/128u and committed via worldeditMutate extrude_face), live 60 fps 3D heightfield
 * terrain sculpting with projected 3D brush falloff ring (worldeditSculpt commit:false -> true),
 * DOOM 2016 83u Slayer eye-height WASD Walk camera, 3D projectile trajectory & FX/.fga overlays,
 * timeline frame-scrub pose articulation, turntable orbit, and flush stats footer.
 * Pure 7-bit ASCII.
 */
var DfIdeViewport = (function () {
  'use strict';

  var PASS_NAMES = {
    0: 'Lit PBR',
    1: 'Alpha & Backface',
    2: 'Emissive',
    3: 'Collision',
    4: 'AI Nav',
    5: 'UV Checker',
    6: 'Base Color',
    7: 'Normals',
    8: 'Roughness',
    9: 'Hit Zones'
  };

  var CAMERA_PRESETS = {
    perspective: { label: 'Perspective',    yaw: -41.0, pitch: 20.0, fov: 50.0, dist: 148.0, worldDist: 1480.0, worldFov: 52.0 },
    front:       { label: 'Front',          yaw: 0.0,   pitch: 0.0,  fov: 18.0, dist: 420.0, worldDist: 3200.0, worldFov: 22.0 },
    right:       { label: 'Right',          yaw: -90.0, pitch: 0.0,  fov: 18.0, dist: 420.0, worldDist: 3200.0, worldFov: 22.0 },
    top:         { label: 'Top',            yaw: -90.0, pitch: 89.0, fov: 18.0, dist: 460.0, worldDist: 3600.0, worldFov: 22.0 },
    walk:        { label: 'Walk (83u Eye)', yaw: 35.0,  pitch: -3.0, fov: 90.0, dist: 160.0, worldDist: 160.0,  worldFov: 90.0 }
  };

  var DOOM_EYE_HEIGHT = 83.0;
  var activeInstance = null;

  function postHost(payload) {
    if (window.chrome && window.chrome.webview && window.chrome.webview.postMessage) {
      window.chrome.webview.postMessage(payload);
      return true;
    }
    return false;
  }

  function isEditableTarget(el) {
    if (!el || !el.tagName) return false;
    var tag = el.tagName.toLowerCase();
    if (tag === 'input' || tag === 'textarea' || tag === 'select') return true;
    return !!el.isContentEditable;
  }

  function create(opts) {
    var canvas = opts.canvas;
    var ctx = canvas ? canvas.getContext('2d', { willReadFrequently: true }) : null;
    var st = {
      yawDeg: -41.0,
      pitchDeg: 20.0,
      dist: 148.0,
      target: [0.0, 0.0, 36.0],
      fov: 50.0,
      camView: 'perspective',
      walkEye: [-180.0, -110.0, DOOM_EYE_HEIGHT],
      walkFloorZ: 0.0,
      walkKeys: { w: false, a: false, s: false, d: false, shift: false },
      walkRafId: 0,
      walkStepInFlight: false,
      debugMode: 0,
      timeS: 0.0,
      turntable: false,
      overlays: { grid: true, bounds: false, wire: false, sockets: false },
      targetAsset: '',
      splitPreview: false,
      inFlight: false,
      queued: false,
      framesRendered: 0,
      lastSource: 'pending',
      lastTris: 0,
      lastSurfaces: 0,
      lastNonBlank: false,
      lastChecksum: 0,
      dragging: false,
      dragPan: false,
      lastX: 0,
      lastY: 0,
      pointerDown: false,
      pointerId: -1,
      downX: 0,
      downY: 0,
      latestX: 0,
      latestY: 0,
      pickPending: false,
      pickSeq: 0,
      gizmoDragging: false,
      dragInFlight: false,
      queuedDragXY: null,
      hoverInFlight: false,
      queuedHoverXY: null,
      activeGizmo: null,
      activeHandle: 'none',
      gizmos: [],
      /* Phase 7 3D World, Terrain Sculpt & Composer Overlay state */
      worldActive: false,
      worldFramed: false,
      worldRoomName: 'arena_main',
      worldNavHull: 'monster48',
      worldTool: 'select',
      worldGridSnap: 16.0,
      worldSelectedId: '',
      worldHoverFace: 'none',
      worldLabel: '',
      worldPickPending: false,
      worldFaceDragging: false,
      worldDragItemId: '',
      worldDragFace: 'none',
      worldDragDelta: 0.0,
      worldDragMoved: false,
      worldClickCandidateId: '',
      terrainSculpting: false,
      terrainPickPending: false,
      terrainInFlight: false,
      queuedTerrainXY: null,
      sculptOpts: {
        op: 'raise',
        terrainId: 't1',
        radius: 256.0,
        strength: 18.0,
        targetZ: 0.0,
        paintLayer: 0,
        seed: 1337
      },
      sculptStartXY: [0.0, 0.0],
      sculptLastXY: [0.0, 0.0],
      scaleRefs: {
        slayer: true,
        jumpRings: true,
        monster48: false,
        monster96: false,
        monster128: false,
        doorways: true,
        navmesh: true,
        steepSlopes: true
      },
      composerDomain: '',
      previewFrame: 0,
      previewTotalFrames: 0,
      frameRpcInFlight: false,
      queuedPreviewFrame: null,
      frameWaiters: [],
      rafId: 0,
      waiters: []
    };

    function byId(id) { return document.getElementById(id); }

    function gizmosVisible() {
      return !st.worldActive && !!(st.overlays.sockets || st.overlays.bounds || st.debugMode === 9);
    }

    function overlayMask() {
      var m = 0;
      if (st.overlays.grid) m |= 1;
      if (st.overlays.bounds) m |= 2;
      if (st.overlays.wire) m |= 4;
      if (st.overlays.sockets) m |= 8;
      return m;
    }

    function ensureFooterSlot(id) {
      var el = byId(id);
      if (el) return el;
      var footer = byId('viewportFooter');
      if (!footer) return null;
      el = document.createElement('span');
      el.id = id;
      var spacer = footer.querySelector('.df-vp-footer-spacer');
      if (spacer) footer.insertBefore(el, spacer);
      else footer.appendChild(el);
      return el;
    }

    function computeEyeAndTarget() {
      var yaw = st.yawDeg * (Math.PI / 180.0);
      var pitch = st.pitchDeg * (Math.PI / 180.0);
      var cp = Math.cos(pitch);
      if (st.camView === 'walk') {
        var ex = st.walkEye[0], ey = st.walkEye[1], ez = st.walkEye[2];
        return {
          eye: [ex, ey, ez],
          target: [
            ex + cp * Math.cos(yaw) * 160.0,
            ey + cp * Math.sin(yaw) * 160.0,
            ez + Math.sin(pitch) * 160.0
          ]
        };
      }
      return {
        eye: [
          st.target[0] + st.dist * cp * Math.cos(yaw),
          st.target[1] + st.dist * cp * Math.sin(yaw),
          st.target[2] + st.dist * Math.sin(pitch)
        ],
        target: [st.target[0], st.target[1], st.target[2]]
      };
    }

    function syncCanvasSize() {
      if (!canvas) return { w: 640, h: 400 };
      var rect = canvas.getBoundingClientRect();
      var w = Math.max(160, Math.min(1400, Math.round(rect.width || canvas.width || 640)));
      var h = Math.max(120, Math.min(1000, Math.round(rect.height || canvas.height || 400)));
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      return { w: w, h: h };
    }

    function canvasLocalXY(clientX, clientY) {
      var dims = syncCanvasSize();
      if (!canvas) return { x: 0, y: 0, w: dims.w, h: dims.h };
      var rect = canvas.getBoundingClientRect();
      var rw = rect.width > 1 ? rect.width : dims.w;
      var rh = rect.height > 1 ? rect.height : dims.h;
      return {
        x: (clientX - rect.left) * (dims.w / rw),
        y: (clientY - rect.top) * (dims.h / rh),
        w: dims.w,
        h: dims.h
      };
    }

    function cameraPayload() {
      var ct = computeEyeAndTarget();
      return {
        eye: ct.eye,
        target: ct.target,
        fov: st.fov
      };
    }

    function fmtInt(n) {
      return String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    }

    function updateFooter() {
      var passEl = byId('vpStatPass');
      if (passEl) passEl.textContent = PASS_NAMES[st.debugMode] || 'Lit PBR';
      var srcEl = byId('vpStatSource');
      if (srcEl) {
        srcEl.textContent = st.lastSource === 'd3d11' ? 'Cooked asset (D3D11)'
          : (st.lastSource === 'world_stage' ? '3D World Stage'
          : (st.lastSource === 'pending' ? '' : 'Preview rig'));
      }
      var gizmoEl = ensureFooterSlot('vpStatGizmo');
      if (gizmoEl) {
        if (st.worldActive) {
          gizmoEl.textContent = st.worldLabel || '';
        } else {
          gizmoEl.textContent = (gizmosVisible() && st.activeGizmo && st.activeGizmo.label)
            ? st.activeGizmo.label
            : '';
        }
      }
      var frameEl = ensureFooterSlot('vpStatFrame');
      if (frameEl) {
        frameEl.textContent = st.previewTotalFrames > 0
          ? ('Frame ' + st.previewFrame + ' / ' + st.previewTotalFrames)
          : '';
      }
      var trisEl = byId('vpStatTris');
      if (trisEl) trisEl.textContent = st.lastTris > 0 ? ('Tris ' + fmtInt(st.lastTris)) : '';
      var surfEl = byId('vpStatSurfaces');
      if (surfEl) surfEl.textContent = st.lastSurfaces > 0 ? ('Surfaces ' + st.lastSurfaces) : '';
      var camEl = byId('viewportCamReadout');
      if (camEl) {
        var preset = CAMERA_PRESETS[st.camView] || CAMERA_PRESETS.perspective;
        if (st.camView === 'walk') {
          camEl.textContent = 'Walk (83u Eye)  Z ' + Math.round(st.walkEye[2]) + 'u';
        } else {
          camEl.textContent = preset.label + '  ' + Math.round(st.fov) + ' deg  Dist ' + Math.round(st.dist);
        }
      }
    }

    function sampleCanvasStats(rgba, w, h) {
      var nonZero = 0;
      var hash = 2166136261 >>> 0;
      var minR = 255, maxR = 0, minG = 255, maxG = 0, minB = 255, maxB = 0;
      var step = Math.max(4, Math.floor((w * h) / 1024) * 4);
      for (var i = 0; i + 3 < rgba.length; i += step) {
        var r = rgba[i], g = rgba[i + 1], b = rgba[i + 2];
        if (r || g || b) nonZero++;
        if (r < minR) minR = r;
        if (r > maxR) maxR = r;
        if (g < minG) minG = g;
        if (g > maxG) maxG = g;
        if (b < minB) minB = b;
        if (b > maxB) maxB = b;
        hash = Math.imul(hash ^ ((r << 16) | (g << 8) | b), 16777619) >>> 0;
      }
      var span = (maxR - minR) + (maxG - minG) + (maxB - minB);
      return {
        nonBlank: nonZero > 8 && span > 24,
        checksum: hash
      };
    }

    function drawSplitOverlay(w, h) {
      if (!ctx || !st.splitPreview) return;
      var mid = Math.floor(w * 0.5);
      var cs = getComputedStyle(document.documentElement);
      ctx.save();
      ctx.strokeStyle = (cs.getPropertyValue('--warnText') || '').trim() || 'gray';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(mid + 0.5, 0);
      ctx.lineTo(mid + 0.5, h);
      ctx.stroke();
      ctx.restore();
    }

    function flushWaiters() {
      if (!st.waiters.length) return;
      var list = st.waiters.slice();
      st.waiters.length = 0;
      for (var i = 0; i < list.length; i++) {
        try { list[i](getStats()); } catch (e) {}
      }
    }

    function requestFrame() {
      if (!canvas || !ctx) return Promise.resolve(getStats());
      if (st.inFlight) {
        st.queued = true;
        return new Promise(function (resolve) { st.waiters.push(resolve); });
      }

      st.inFlight = true;
      var dims = syncCanvasSize();
      var ct = computeEyeAndTarget();
      var assetParam = st.worldActive ? '__world__' : (st.targetAsset || '');

      var url = '/api/viewport.rgba?w=' + dims.w + '&h=' + dims.h +
                '&ex=' + ct.eye[0].toFixed(2) + '&ey=' + ct.eye[1].toFixed(2) + '&ez=' + ct.eye[2].toFixed(2) +
                '&tx=' + ct.target[0].toFixed(2) + '&ty=' + ct.target[1].toFixed(2) + '&tz=' + ct.target[2].toFixed(2) +
                '&fov=' + st.fov.toFixed(1) + '&mode=' + st.debugMode +
                '&grid=' + (st.overlays.grid ? 1 : 0) + '&bounds=' + (st.overlays.bounds ? 1 : 0) +
                '&wire=' + (st.overlays.wire ? 1 : 0) + '&sockets=' + (st.overlays.sockets ? 1 : 0) +
                '&t=' + st.timeS.toFixed(3) + '&f=' + st.previewFrame + '&tf=' + st.previewTotalFrames +
                '&asset=' + encodeURIComponent(assetParam);

      return new Promise(function (resolve) {
        st.waiters.push(resolve);
        fetch(url, { cache: 'no-store' })
          .then(function (resp) {
            var src = resp.headers.get('X-Viewport-Source') || 'studio_preview';
            var rw = parseInt(resp.headers.get('X-Viewport-Width') || String(dims.w), 10);
            var rh = parseInt(resp.headers.get('X-Viewport-Height') || String(dims.h), 10);
            var tris = parseInt(resp.headers.get('X-Viewport-Tris') || '0', 10) || 0;
            var surfs = parseInt(resp.headers.get('X-Viewport-Surfaces') || '0', 10) || 0;
            return resp.arrayBuffer().then(function (buf) {
              return { buf: buf, src: src, w: rw, h: rh, tris: tris, surfs: surfs };
            });
          })
          .then(function (res) {
            if (res.buf && res.buf.byteLength === res.w * res.h * 4) {
              if (canvas.width !== res.w || canvas.height !== res.h) {
                canvas.width = res.w;
                canvas.height = res.h;
              }
              var clamped = new Uint8ClampedArray(res.buf);
              var imgData = new ImageData(clamped, res.w, res.h);
              ctx.putImageData(imgData, 0, 0);
              drawSplitOverlay(res.w, res.h);

              var sample = sampleCanvasStats(clamped, res.w, res.h);
              st.lastSource = res.src;
              st.lastTris = res.tris;
              st.lastSurfaces = res.surfs;
              st.lastNonBlank = sample.nonBlank;
              st.lastChecksum = sample.checksum;
              st.framesRendered++;
              updateFooter();
            }
          })
          .catch(function () {})
          .finally(function () {
            st.inFlight = false;
            if (st.queued) {
              st.queued = false;
              requestFrame();
            } else {
              flushWaiters();
            }
          });
      });
    }

    function requestWalkStep(fwd, right) {
      if (st.walkStepInFlight) return;
      st.walkStepInFlight = true;
      if (!postHost({
        cmd: 'viewportWalkStep',
        x: st.walkEye[0],
        y: st.walkEye[1],
        z: st.walkEye[2],
        yaw: st.yawDeg,
        pitch: st.pitchDeg,
        forward: fwd,
        right: right
      })) {
        st.walkStepInFlight = false;
        var yawR = st.yawDeg * (Math.PI / 180.0);
        st.walkEye[0] += Math.cos(yawR) * fwd + Math.sin(yawR) * right;
        st.walkEye[1] += Math.sin(yawR) * fwd - Math.cos(yawR) * right;
        st.walkEye[2] = st.walkFloorZ + DOOM_EYE_HEIGHT;
        updateFooter();
        requestFrame();
      }
    }

    function ensureWalkLoop() {
      if (st.walkRafId || st.camView !== 'walk') return;
      var lastTs = performance.now();
      function tick(now) {
        if (st.camView !== 'walk') { st.walkRafId = 0; return; }
        var anyKey = st.walkKeys.w || st.walkKeys.a || st.walkKeys.s || st.walkKeys.d;
        if (!anyKey) { st.walkRafId = 0; return; }
        var dt = Math.min(0.08, (now - lastTs) * 0.001);
        lastTs = now;
        var speed = (st.walkKeys.shift ? 520.0 : 320.0) * dt;
        var fwd = (st.walkKeys.w ? speed : 0.0) - (st.walkKeys.s ? speed : 0.0);
        var right = (st.walkKeys.d ? speed : 0.0) - (st.walkKeys.a ? speed : 0.0);
        if (fwd !== 0.0 || right !== 0.0) {
          requestWalkStep(fwd, right);
        }
        st.walkRafId = requestAnimationFrame(tick);
      }
      st.walkRafId = requestAnimationFrame(tick);
    }

    function applyCameraDragDelta(dx, dy, isPan) {
      if (dx === 0 && dy === 0) return;
      if (st.camView === 'walk') {
        st.yawDeg -= dx * 0.32;
        st.pitchDeg = Math.max(-82.0, Math.min(82.0, st.pitchDeg - dy * 0.28));
        updateFooter();
        requestFrame();
        return;
      }
      if (isPan) {
        var yaw = st.yawDeg * (Math.PI / 180.0);
        var panScale = st.dist * 0.0022 * (st.fov / 50.0);
        st.target[0] += Math.sin(yaw) * dx * panScale;
        st.target[1] -= Math.cos(yaw) * dx * panScale;
        st.target[2] += dy * panScale;
      } else {
        st.yawDeg -= dx * 0.45;
        st.pitchDeg = Math.max(-78.0, Math.min(89.0, st.pitchDeg + dy * 0.35));
        if (st.camView !== 'perspective') {
          st.camView = 'perspective';
          st.fov = st.worldActive ? 52.0 : 50.0;
          st.dist = st.worldActive ? Math.min(st.dist, 2200.0) : Math.min(st.dist, 220.0);
          var sel = byId('viewportCameraSelect');
          if (sel) sel.value = 'perspective';
        }
      }
      updateFooter();
      requestFrame();
    }

    function sendGizmoPick(op, clientX, clientY) {
      var pt = canvasLocalXY(clientX, clientY);
      return postHost({
        cmd: 'viewportGizmoPick',
        op: op,
        reqSeq: op === 'down' ? (++st.pickSeq) : st.pickSeq,
        asset: st.targetAsset || '',
        mode: st.debugMode,
        overlays: overlayMask(),
        cam: cameraPayload(),
        w: pt.w,
        h: pt.h,
        x: pt.x,
        y: pt.y
      });
    }

    function sendWorldPick(op, clientX, clientY) {
      var pt = canvasLocalXY(clientX, clientY);
      return postHost({
        cmd: 'viewportWorldPick',
        op: op,
        reqSeq: op === 'down' ? (++st.pickSeq) : st.pickSeq,
        cam: cameraPayload(),
        w: pt.w,
        h: pt.h,
        x: pt.x,
        y: pt.y
      });
    }

    function sendTerrainRay(cmdName, op, clientX, clientY) {
      var pt = canvasLocalXY(clientX, clientY);
      return postHost({
        cmd: cmdName,
        op: op,
        reqSeq: op === 'down' ? (++st.pickSeq) : st.pickSeq,
        cam: cameraPayload(),
        w: pt.w,
        h: pt.h,
        x: pt.x,
        y: pt.y
      });
    }

    function sendSculptStroke(centerXY, endXY, commit) {
      postHost({
        cmd: 'worldeditSculpt',
        roomName: st.worldRoomName,
        commit: !!commit,
        stroke: {
          op: st.sculptOpts.op,
          terrainId: st.sculptOpts.terrainId,
          center_xy: [centerXY[0], centerXY[1]],
          end_xy: [endXY[0], endXY[1]],
          radius: st.sculptOpts.radius,
          strength: st.sculptOpts.strength,
          target_z: st.sculptOpts.targetZ,
          paint_layer: st.sculptOpts.paintLayer,
          seed: st.sculptOpts.seed
        }
      });
    }

    function dispatchHoverPick(clientX, clientY) {
      if (st.worldActive) {
        if (st.camView === 'walk') return;
        if (st.hoverInFlight) {
          st.queuedHoverXY = [clientX, clientY];
          return;
        }
        st.hoverInFlight = true;
        var sent = (st.worldTool === 'terrainSculpt')
          ? sendTerrainRay('viewportTerrainHover', 'hover', clientX, clientY)
          : sendWorldPick('hover', clientX, clientY);
        if (!sent) st.hoverInFlight = false;
        return;
      }
      if (!gizmosVisible()) return;
      if (st.hoverInFlight) {
        st.queuedHoverXY = [clientX, clientY];
        return;
      }
      st.hoverInFlight = true;
      if (!sendGizmoPick('hover', clientX, clientY)) {
        st.hoverInFlight = false;
      }
    }

    function dispatchGizmoDrag(clientX, clientY) {
      if (!st.gizmoDragging) return;
      if (st.dragInFlight) {
        st.queuedDragXY = [clientX, clientY];
        return;
      }
      st.dragInFlight = true;
      var pt = canvasLocalXY(clientX, clientY);
      if (!postHost({
        cmd: 'viewportGizmoDrag',
        cam: cameraPayload(),
        w: pt.w,
        h: pt.h,
        x: pt.x,
        y: pt.y
      })) {
        st.dragInFlight = false;
      }
    }

    function dispatchWorldFaceDrag(clientX, clientY) {
      if (!st.worldFaceDragging) return;
      if (st.dragInFlight) {
        st.queuedDragXY = [clientX, clientY];
        return;
      }
      st.dragInFlight = true;
      var pt = canvasLocalXY(clientX, clientY);
      if (!postHost({
        cmd: 'viewportWorldDrag',
        cam: cameraPayload(),
        w: pt.w,
        h: pt.h,
        x: pt.x,
        y: pt.y
      })) {
        st.dragInFlight = false;
      }
    }

    function dispatchTerrainMove(clientX, clientY) {
      if (!st.terrainSculpting) return;
      if (st.terrainInFlight) {
        st.queuedTerrainXY = [clientX, clientY];
        return;
      }
      st.terrainInFlight = true;
      if (!sendTerrainRay('viewportTerrainPick', 'move', clientX, clientY)) {
        st.terrainInFlight = false;
      }
    }

    function syncCursor() {
      if (!canvas) return;
      if (st.gizmoDragging || st.worldFaceDragging) {
        canvas.style.cursor = 'grabbing';
      } else if (st.worldActive && st.worldTool === 'terrainSculpt') {
        canvas.style.cursor = 'crosshair';
      } else if (st.worldActive && st.worldHoverFace && st.worldHoverFace !== 'none') {
        canvas.style.cursor = 'grab';
      } else if (gizmosVisible() && st.activeHandle && st.activeHandle !== 'none') {
        canvas.style.cursor = 'grab';
      } else {
        canvas.style.cursor = '';
      }
    }

    function setDebugMode(mode) {
      var m = Math.max(0, Math.min(9, parseInt(mode, 10) || 0));
      st.debugMode = m;
      var sel = byId('viewportPassSelect');
      if (sel && String(sel.value) !== String(m)) {
        sel.value = String(m);
      }
      if (m === 9 && !st.worldActive) {
        postHost({ cmd: 'gizmoList', relPath: st.targetAsset || '' });
      }
      syncCursor();
      updateFooter();
      return requestFrame();
    }

    function setCameraPreset(view) {
      var key = CAMERA_PRESETS[view] ? view : 'perspective';
      var preset = CAMERA_PRESETS[key];
      st.camView = key;
      st.yawDeg = preset.yaw;
      st.pitchDeg = preset.pitch;
      st.fov = st.worldActive ? preset.worldFov : preset.fov;
      st.dist = st.worldActive ? preset.worldDist : preset.dist;
      st.target = st.worldActive ? [0.0, 0.0, 88.0] : [0.0, 0.0, 36.0];
      var sel = byId('viewportCameraSelect');
      if (sel && sel.value !== st.camView) sel.value = st.camView;
      if (key === 'walk') {
        if (st.turntable) setTurntable(false);
        requestWalkStep(0.0, 0.0);
      }
      syncCursor();
      updateFooter();
      return requestFrame();
    }

    function setCameraView(view) {
      return setCameraPreset(view);
    }

    function setOverlay(name, on) {
      if (!(name in st.overlays)) return requestFrame();
      st.overlays[name] = !!on;
      var ids = { grid: 'btnVpGrid', bounds: 'btnVpBounds', wire: 'btnVpWire', sockets: 'btnVpSockets' };
      var btn = byId(ids[name]);
      if (btn) {
        btn.setAttribute('aria-pressed', st.overlays[name] ? 'true' : 'false');
        btn.classList.toggle('active', st.overlays[name]);
      }
      if (!st.worldActive && st.overlays[name] && (name === 'sockets' || name === 'bounds')) {
        postHost({ cmd: 'gizmoList', relPath: st.targetAsset || '' });
      }
      if (!gizmosVisible()) {
        st.activeHandle = 'none';
      }
      syncCursor();
      updateFooter();
      return requestFrame();
    }

    function toggleOverlay(name) {
      return setOverlay(name, !st.overlays[name]);
    }

    function setTurntable(on) {
      st.turntable = !!on;
      var turnBtn = byId('btnTurntable');
      if (turnBtn) {
        turnBtn.setAttribute('aria-pressed', st.turntable ? 'true' : 'false');
        turnBtn.classList.toggle('active', st.turntable);
      }
      var menuTurn = byId('menuViewTurntable');
      if (menuTurn) menuTurn.setAttribute('aria-checked', st.turntable ? 'true' : 'false');
      if (st.turntable && !st.rafId) {
        var lastTs = performance.now();
        var step = function (now) {
          if (!st.turntable) { st.rafId = 0; return; }
          var dt = Math.min(0.1, (now - lastTs) * 0.001);
          lastTs = now;
          st.yawDeg = (st.yawDeg + dt * 28.0) % 360.0;
          st.timeS += dt;
          requestFrame();
          st.rafId = requestAnimationFrame(step);
        };
        st.rafId = requestAnimationFrame(step);
      }
    }

    function toggleTurntable() {
      setTurntable(!st.turntable);
      return st.turntable;
    }

    function resetCamera() {
      return setCameraPreset(st.camView || 'perspective');
    }

    function activateWorldCameraFrame(enableWorld) {
      var prev = st.worldActive;
      st.worldActive = !!enableWorld;
      if (st.worldActive && !prev) {
        if (st.camView !== 'walk' && st.dist < 320.0) {
          var wp = CAMERA_PRESETS[st.camView] || CAMERA_PRESETS.perspective;
          st.dist = wp.worldDist;
          st.fov = wp.worldFov;
          st.target = [0.0, 0.0, 88.0];
        }
        st.worldFramed = true;
      } else if (!st.worldActive && prev) {
        if (st.camView === 'walk') {
          st.camView = 'perspective';
          var sel = byId('viewportCameraSelect');
          if (sel) sel.value = 'perspective';
        }
        var ap = CAMERA_PRESETS[st.camView] || CAMERA_PRESETS.perspective;
        st.dist = ap.dist;
        st.fov = ap.fov;
        st.target = [0.0, 0.0, 36.0];
        st.worldHoverFace = 'none';
      }
      syncCursor();
      updateFooter();
    }

    function setTargetAsset(relPath) {
      var next = String(relPath || '');
      var changed = (next !== st.targetAsset);
      st.targetAsset = next;
      var isWorldFile = /(\.world\.json|\.map)$/i.test(next) || /^map-modules\//i.test(next);
      if (isWorldFile) {
        activateWorldCameraFrame(true);
        postHost({ cmd: 'viewportSetWorldActive', active: true });
      } else if (next && st.worldActive) {
        activateWorldCameraFrame(false);
        postHost({ cmd: 'viewportSetWorldActive', active: false });
      }
      if (changed && !st.worldActive) {
        st.activeGizmo = null;
        st.activeHandle = 'none';
        postHost({ cmd: 'gizmoList', relPath: st.targetAsset });
      }
      syncCursor();
      updateFooter();
      return requestFrame();
    }

    function setSplitPreview(on) {
      st.splitPreview = !!on;
      var badge = byId('viewportSplitBadge');
      if (badge) badge.hidden = !st.splitPreview;
      return requestFrame();
    }

    function flushFrameRpc() {
      if (st.frameRpcInFlight || !st.queuedPreviewFrame) return;
      var req = st.queuedPreviewFrame;
      st.queuedPreviewFrame = null;
      st.frameRpcInFlight = true;
      if (!postHost({ cmd: 'viewportSetFrame', frame: req.frame, totalFrames: req.totalFrames })) {
        st.frameRpcInFlight = false;
        requestFrame().then(function (stats) {
          var list = st.frameWaiters.slice();
          st.frameWaiters.length = 0;
          for (var i = 0; i < list.length; i++) list[i](stats);
        });
      }
    }

    function setPreviewFrame(frame, totalFrames) {
      var total = Math.max(0, parseInt(totalFrames, 10) || 0);
      var f = total > 0 ? Math.max(0, Math.min(total, parseInt(frame, 10) || 0)) : 0;
      st.previewFrame = f;
      st.previewTotalFrames = total;
      updateFooter();
      return new Promise(function (resolve) {
        st.frameWaiters.push(resolve);
        st.queuedPreviewFrame = { frame: f, totalFrames: total };
        flushFrameRpc();
      });
    }

    function listGizmos(relPath) {
      postHost({ cmd: 'gizmoList', relPath: typeof relPath === 'string' ? relPath : (st.targetAsset || '') });
    }

    /* Phase 7 Public JS Helpers on window.DoomforgeViewport */
    function setWorldTool(mode, toolOpts) {
      var m = String(mode || 'select');
      if (m === 'sculpt') m = 'terrainSculpt';
      st.worldTool = m;
      var o = toolOpts && typeof toolOpts === 'object' ? toolOpts : {};
      if (m === 'none') {
        activateWorldCameraFrame(false);
      } else {
        activateWorldCameraFrame(true);
      }
      if (typeof o.roomName === 'string' && o.roomName) st.worldRoomName = o.roomName;
      if (typeof o.navHull === 'string' && o.navHull) st.worldNavHull = o.navHull;
      if (typeof o.grid === 'number' || typeof o.snapGrid === 'number') {
        st.worldGridSnap = Math.max(1.0, Number(o.grid || o.snapGrid || 16.0));
      }
      if (typeof o.selectedId === 'string') st.worldSelectedId = o.selectedId;
      if (typeof o.brushOp === 'string' || typeof o.op === 'string') st.sculptOpts.op = String(o.brushOp || o.op);
      if (typeof o.terrainId === 'string') st.sculptOpts.terrainId = o.terrainId;
      if (typeof o.radius === 'number') st.sculptOpts.radius = Math.max(8.0, o.radius);
      if (typeof o.strength === 'number') st.sculptOpts.strength = o.strength;
      if (typeof o.targetZ === 'number' || typeof o.target_z === 'number') {
        st.sculptOpts.targetZ = Number(o.targetZ != null ? o.targetZ : o.target_z);
      }
      if (o.paintLayer != null || o.paint_layer != null) {
        var pl = o.paintLayer != null ? o.paintLayer : o.paint_layer;
        var layerMap = { rock: 0, ash_dirt: 1, ash: 1, tech_metal: 2, metal: 2, hell_lava: 3, lava: 3 };
        st.sculptOpts.paintLayer = typeof pl === 'string' ? (layerMap[pl] || 0) : (parseInt(pl, 10) || 0);
      }
      if (typeof o.seed === 'number') st.sculptOpts.seed = o.seed >>> 0;
      if (m === 'walk') {
        setCameraPreset('walk');
      }
      postHost({ cmd: 'viewportSetWorldTool', mode: m, opts: o });
      syncCursor();
      updateFooter();
      return requestFrame();
    }

    function setWorldScene(previewObj) {
      if (!previewObj) {
        activateWorldCameraFrame(false);
        postHost({ cmd: 'viewportSetWorldScene', scene: null });
        return requestFrame();
      }
      if (typeof previewObj.roomName === 'string' && previewObj.roomName) {
        st.worldRoomName = previewObj.roomName;
      } else if (typeof previewObj.room_name === 'string' && previewObj.room_name) {
        st.worldRoomName = previewObj.room_name;
      }
      if (typeof previewObj.navHull === 'string' && previewObj.navHull) {
        st.worldNavHull = previewObj.navHull;
      } else if (typeof previewObj.nav_hull === 'string' && previewObj.nav_hull) {
        st.worldNavHull = previewObj.nav_hull;
      }
      activateWorldCameraFrame(true);
      postHost({
        cmd: 'viewportSetWorldScene',
        roomName: st.worldRoomName,
        scene: previewObj
      });
      return requestFrame();
    }

    function setComposerOverlay(domain, previewObj) {
      var dom = String(domain || '').toLowerCase();
      st.composerDomain = (dom === 'none') ? '' : dom;
      if (st.composerDomain && st.composerDomain !== 'hud') {
        activateWorldCameraFrame(false);
      }
      postHost({
        cmd: 'viewportSetComposerOverlay',
        domain: st.composerDomain,
        overlay: previewObj || {}
      });
      return requestFrame();
    }

    function setScaleRefs(flags) {
      var f = flags && typeof flags === 'object' ? flags : {};
      Object.keys(f).forEach(function (k) {
        if (k in st.scaleRefs) st.scaleRefs[k] = !!f[k];
      });
      postHost({ cmd: 'viewportSetScaleRefs', flags: f });
      return requestFrame();
    }

    function onHostMessage(msg) {
      if (!msg || !msg.kind) return;

      if (msg.kind === 'viewportFrameSet') {
        st.frameRpcInFlight = false;
        if (st.queuedPreviewFrame) {
          flushFrameRpc();
          return;
        }
        requestFrame().then(function (stats) {
          var list = st.frameWaiters.slice();
          st.frameWaiters.length = 0;
          for (var i = 0; i < list.length; i++) {
            try { list[i](stats); } catch (e) {}
          }
        });
        return;
      }

      if (msg.kind === 'worldeditScene') {
        if (msg.roomName) st.worldRoomName = msg.roomName;
        if (msg.navHull) st.worldNavHull = msg.navHull;
        if (msg.selectedId) st.worldSelectedId = msg.selectedId;
        activateWorldCameraFrame(true);
        requestFrame();
        return;
      }

      if (msg.kind === 'worldeditSculpted') {
        requestFrame();
        return;
      }

      if (msg.kind === 'composerDocLoaded' || msg.kind === 'composerPreviewResult' || msg.kind === 'composerCompileResult') {
        if (msg.domain && msg.domain !== 'hud') {
          st.composerDomain = msg.domain;
          activateWorldCameraFrame(false);
          requestFrame();
        }
        return;
      }

      if (msg.kind === 'viewportWalkPose') {
        st.walkStepInFlight = false;
        if (Array.isArray(msg.eye) && msg.eye.length >= 3) {
          st.walkEye = [Number(msg.eye[0]), Number(msg.eye[1]), Number(msg.eye[2])];
        }
        if (typeof msg.floorZ === 'number') st.walkFloorZ = msg.floorZ;
        updateFooter();
        requestFrame();
        return;
      }

      if (msg.kind === 'viewportWorldPicked') {
        if (msg.op === 'hover') {
          st.hoverInFlight = false;
          if (!st.pointerDown && !st.worldFaceDragging) {
            st.worldHoverFace = msg.hitFace ? (msg.face || 'none') : 'none';
            if (typeof msg.label === 'string') st.worldLabel = msg.label;
            syncCursor();
            updateFooter();
            if (msg.changed) requestFrame();
          }
          if (st.queuedHoverXY && !st.pointerDown && !st.worldFaceDragging) {
            var wqh = st.queuedHoverXY;
            st.queuedHoverXY = null;
            dispatchHoverPick(wqh[0], wqh[1]);
          } else {
            st.queuedHoverXY = null;
          }
          return;
        }

        if (msg.op === 'select') {
          if (msg.selectedId) st.worldSelectedId = msg.selectedId;
          if (typeof msg.label === 'string') st.worldLabel = msg.label;
          updateFooter();
          requestFrame();
          try {
            window.dispatchEvent(new CustomEvent('doomforge:worldSelect', { detail: { id: st.worldSelectedId } }));
          } catch (e) {}
          return;
        }

        if (msg.op === 'down' && msg.reqSeq === st.pickSeq) {
          st.worldPickPending = false;
          if (!st.pointerDown) {
            if (msg.hitFace) postHost({ cmd: 'viewportWorldCancel' });
            return;
          }
          if (msg.hitFace) {
            if (st.turntable) setTurntable(false);
            st.worldFaceDragging = true;
            st.dragging = false;
            st.worldDragItemId = msg.itemId || st.worldSelectedId;
            st.worldDragFace = msg.face || '+x';
            st.worldDragDelta = 0.0;
            st.worldDragMoved = false;
            st.worldHoverFace = st.worldDragFace;
            if (typeof msg.label === 'string') st.worldLabel = msg.label;
            syncCursor();
            updateFooter();
            requestFrame();
            if (st.latestX !== st.downX || st.latestY !== st.downY) {
              dispatchWorldFaceDrag(st.latestX, st.latestY);
            }
          } else {
            st.worldFaceDragging = false;
            st.worldClickCandidateId = msg.hitItem ? (msg.itemId || '') : '';
            st.dragging = true;
            st.dragPan = false;
            st.lastX = st.latestX;
            st.lastY = st.latestY;
            applyCameraDragDelta(st.latestX - st.downX, st.latestY - st.downY, false);
          }
        }
        return;
      }

      if (msg.kind === 'viewportWorldDragged') {
        st.dragInFlight = false;
        if (typeof msg.delta === 'number') st.worldDragDelta = msg.delta;
        if (typeof msg.moved === 'boolean') st.worldDragMoved = msg.moved;
        if (typeof msg.label === 'string') st.worldLabel = msg.label;
        updateFooter();
        requestFrame();
        if (st.queuedDragXY && st.worldFaceDragging) {
          var wqd = st.queuedDragXY;
          st.queuedDragXY = null;
          dispatchWorldFaceDrag(wqd[0], wqd[1]);
        } else {
          st.queuedDragXY = null;
        }
        return;
      }

      if (msg.kind === 'viewportWorldCancelled') {
        if (typeof msg.label === 'string') st.worldLabel = msg.label;
        syncCursor();
        updateFooter();
        requestFrame();
        return;
      }

      if (msg.kind === 'viewportTerrainHit') {
        if (msg.op === 'hover') {
          st.hoverInFlight = false;
          if (msg.hit && Array.isArray(msg.pos)) {
            st.worldLabel = 'Terrain (' + Math.round(msg.pos[0]) + ', ' + Math.round(msg.pos[1]) + ', ' + Math.round(msg.pos[2]) + ')  Slope ' + Number(msg.slopeDeg || 0).toFixed(1) + ' deg';
            updateFooter();
          }
          if (msg.changed) requestFrame();
          if (st.queuedHoverXY && !st.pointerDown) {
            var tqh = st.queuedHoverXY;
            st.queuedHoverXY = null;
            dispatchHoverPick(tqh[0], tqh[1]);
          } else {
            st.queuedHoverXY = null;
          }
          return;
        }

        if (msg.op === 'down' && msg.reqSeq === st.pickSeq) {
          st.terrainPickPending = false;
          if (!st.pointerDown) return;
          if (msg.hit && Array.isArray(msg.pos)) {
            if (st.turntable) setTurntable(false);
            st.terrainSculpting = true;
            st.dragging = false;
            if (msg.terrainId) st.sculptOpts.terrainId = msg.terrainId;
            st.sculptStartXY = [Number(msg.pos[0]), Number(msg.pos[1])];
            st.sculptLastXY = [Number(msg.pos[0]), Number(msg.pos[1])];
            if (st.sculptOpts.op !== 'ramp_grade') {
              sendSculptStroke(st.sculptLastXY, st.sculptLastXY, false);
            } else {
              requestFrame();
            }
          } else {
            st.terrainSculpting = false;
            st.dragging = true;
            st.dragPan = false;
            st.lastX = st.latestX;
            st.lastY = st.latestY;
            applyCameraDragDelta(st.latestX - st.downX, st.latestY - st.downY, false);
          }
          return;
        }

        if (msg.op === 'move') {
          st.terrainInFlight = false;
          if (st.terrainSculpting && msg.hit && Array.isArray(msg.pos)) {
            st.sculptLastXY = [Number(msg.pos[0]), Number(msg.pos[1])];
            if (st.sculptOpts.op === 'ramp_grade') {
              requestFrame();
            } else {
              sendSculptStroke(st.sculptLastXY, st.sculptLastXY, false);
            }
          }
          if (st.queuedTerrainXY && st.terrainSculpting) {
            var tqm = st.queuedTerrainXY;
            st.queuedTerrainXY = null;
            dispatchTerrainMove(tqm[0], tqm[1]);
          } else {
            st.queuedTerrainXY = null;
          }
          return;
        }
        return;
      }

      if (msg.kind === 'gizmoListResult') {
        st.gizmos = Array.isArray(msg.gizmos) ? msg.gizmos : [];
        if (typeof msg.selected === 'number' && msg.selected >= 0 && msg.selected < st.gizmos.length) {
          st.activeGizmo = st.gizmos[msg.selected];
        } else if (!st.gizmoDragging) {
          st.activeGizmo = null;
        }
        updateFooter();
        if (gizmosVisible()) requestFrame();
        return;
      }

      if (msg.kind === 'viewportGizmoPicked') {
        if (msg.op === 'hover') {
          st.hoverInFlight = false;
          if (!st.pointerDown && !st.gizmoDragging) {
            st.activeHandle = msg.hit ? (msg.handle || 'none') : 'none';
            if (msg.gizmo) st.activeGizmo = msg.gizmo;
            syncCursor();
            updateFooter();
            if (msg.changed) requestFrame();
          }
          if (st.queuedHoverXY && !st.pointerDown && !st.gizmoDragging) {
            var qh = st.queuedHoverXY;
            st.queuedHoverXY = null;
            dispatchHoverPick(qh[0], qh[1]);
          } else {
            st.queuedHoverXY = null;
          }
          return;
        }

        if (msg.op === 'down' && msg.reqSeq === st.pickSeq) {
          st.pickPending = false;
          if (!st.pointerDown) {
            if (msg.hit) {
              st.activeGizmo = msg.gizmo || st.activeGizmo;
              postHost({ cmd: 'viewportGizmoCancel' });
              updateFooter();
              requestFrame();
            }
            return;
          }
          if (msg.hit) {
            if (st.turntable) setTurntable(false);
            st.gizmoDragging = true;
            st.dragging = false;
            st.activeHandle = msg.handle || 'none';
            if (msg.gizmo) st.activeGizmo = msg.gizmo;
            syncCursor();
            updateFooter();
            requestFrame();
            if (st.latestX !== st.downX || st.latestY !== st.downY) {
              dispatchGizmoDrag(st.latestX, st.latestY);
            }
          } else {
            st.gizmoDragging = false;
            st.dragging = true;
            st.dragPan = false;
            st.lastX = st.latestX;
            st.lastY = st.latestY;
            applyCameraDragDelta(st.latestX - st.downX, st.latestY - st.downY, false);
          }
        }
        return;
      }

      if (msg.kind === 'viewportGizmoDragged') {
        st.dragInFlight = false;
        if (msg.gizmo) {
          st.activeGizmo = msg.gizmo;
          updateFooter();
        }
        requestFrame();
        if (st.queuedDragXY && st.gizmoDragging) {
          var qd = st.queuedDragXY;
          st.queuedDragXY = null;
          dispatchGizmoDrag(qd[0], qd[1]);
        } else {
          st.queuedDragXY = null;
        }
        return;
      }

      if (msg.kind === 'gizmoApplied' || msg.kind === 'viewportGizmoCancelled') {
        if (msg.gizmo) st.activeGizmo = msg.gizmo;
        syncCursor();
        updateFooter();
        requestFrame();
        return;
      }

      if (msg.kind === 'undoRedoResult' && msg.ok) {
        requestFrame();
      }
    }

    function bindEvents() {
      if (!canvas) return;

      canvas.addEventListener('pointerdown', function (e) {
        var wantPan = (e.button === 1 || e.button === 2 || e.shiftKey);
        st.pointerDown = true;
        st.pointerId = e.pointerId;
        st.downX = e.clientX;
        st.downY = e.clientY;
        st.latestX = e.clientX;
        st.latestY = e.clientY;
        st.worldClickCandidateId = '';
        try { canvas.setPointerCapture(e.pointerId); } catch (err) {}

        if (!wantPan && e.button === 0 && st.worldActive && st.camView !== 'walk') {
          if (st.worldTool === 'terrainSculpt') {
            if (sendTerrainRay('viewportTerrainPick', 'down', e.clientX, e.clientY)) {
              st.terrainPickPending = true;
              st.dragging = false;
              st.terrainSculpting = false;
              return;
            }
          } else if (sendWorldPick('down', e.clientX, e.clientY)) {
            st.worldPickPending = true;
            st.dragging = false;
            st.worldFaceDragging = false;
            return;
          }
        }

        if (!wantPan && e.button === 0 && gizmosVisible() && sendGizmoPick('down', e.clientX, e.clientY)) {
          st.pickPending = true;
          st.dragging = false;
          st.gizmoDragging = false;
          return;
        }

        st.pickPending = false;
        st.worldPickPending = false;
        st.terrainPickPending = false;
        st.gizmoDragging = false;
        st.worldFaceDragging = false;
        st.terrainSculpting = false;
        st.dragging = true;
        st.dragPan = wantPan;
        st.lastX = e.clientX;
        st.lastY = e.clientY;
      });

      canvas.addEventListener('pointermove', function (e) {
        st.latestX = e.clientX;
        st.latestY = e.clientY;
        if (st.pickPending || st.worldPickPending || st.terrainPickPending) {
          return;
        }
        if (st.terrainSculpting) {
          dispatchTerrainMove(e.clientX, e.clientY);
          return;
        }
        if (st.worldFaceDragging) {
          dispatchWorldFaceDrag(e.clientX, e.clientY);
          return;
        }
        if (st.gizmoDragging) {
          dispatchGizmoDrag(e.clientX, e.clientY);
          return;
        }
        if (!st.dragging) {
          if (st.worldActive || gizmosVisible()) dispatchHoverPick(e.clientX, e.clientY);
          return;
        }
        var dx = e.clientX - st.lastX;
        var dy = e.clientY - st.lastY;
        st.lastX = e.clientX;
        st.lastY = e.clientY;
        applyCameraDragDelta(dx, dy, st.dragPan);
      });

      function endDrag(e, cancelled) {
        var wasGizmoDrag = st.gizmoDragging;
        var wasWorldDrag = st.worldFaceDragging;
        var wasSculpt = st.terrainSculpting;
        var movedPx = e ? (Math.abs(e.clientX - st.downX) + Math.abs(e.clientY - st.downY)) : 999;
        st.pointerDown = false;
        st.pickPending = false;
        st.worldPickPending = false;
        st.terrainPickPending = false;
        st.queuedDragXY = null;
        st.queuedTerrainXY = null;
        if (st.dragging) st.dragging = false;

        if (st.terrainSculpting) {
          st.terrainSculpting = false;
          syncCursor();
          if (!cancelled) {
            var startPt = (st.sculptOpts.op === 'ramp_grade') ? st.sculptStartXY : st.sculptLastXY;
            sendSculptStroke(startPt, st.sculptLastXY, true);
          }
          sendTerrainRay('viewportTerrainHover', 'up', st.latestX, st.latestY);
        } else if (st.worldFaceDragging) {
          st.worldFaceDragging = false;
          syncCursor();
          if (cancelled) {
            postHost({ cmd: 'viewportWorldCancel' });
          } else if (st.worldDragMoved && Math.abs(st.worldDragDelta) > 0.01) {
            postHost({
              cmd: 'worldeditMutate',
              roomName: st.worldRoomName,
              navHull: st.worldNavHull,
              op: {
                op: 'extrude_face',
                id: st.worldDragItemId,
                face: st.worldDragFace,
                delta: st.worldDragDelta,
                grid: st.worldGridSnap
              }
            });
          } else {
            postHost({ cmd: 'viewportWorldCancel' });
          }
        } else if (st.gizmoDragging) {
          st.gizmoDragging = false;
          syncCursor();
          if (cancelled) {
            postHost({ cmd: 'viewportGizmoCancel' });
          } else {
            if (e && (e.clientX !== st.downX || e.clientY !== st.downY)) {
              var pt = canvasLocalXY(e.clientX, e.clientY);
              postHost({ cmd: 'viewportGizmoDrag', cam: cameraPayload(), w: pt.w, h: pt.h, x: pt.x, y: pt.y });
            }
            postHost({ cmd: 'viewportGizmoCommit', asset: st.targetAsset || '' });
          }
        } else if (!cancelled && st.worldActive && st.worldClickCandidateId && movedPx < 5 && e) {
          sendWorldPick('select', e.clientX, e.clientY);
        }

        if (wasGizmoDrag || wasWorldDrag || wasSculpt || e) {
          try { if (e) canvas.releasePointerCapture(e.pointerId); } catch (err) {}
        }
      }

      canvas.addEventListener('pointerup', function (e) { endDrag(e, false); });
      canvas.addEventListener('pointercancel', function (e) { endDrag(e, true); });
      canvas.addEventListener('pointerleave', function () {
        if (!st.pointerDown && !st.gizmoDragging && !st.worldFaceDragging) {
          if (st.activeHandle !== 'none' || st.worldHoverFace !== 'none') {
            st.activeHandle = 'none';
            st.worldHoverFace = 'none';
            syncCursor();
          }
        }
      });

      window.addEventListener('keydown', function (e) {
        if (e.key === 'Escape' && (st.gizmoDragging || st.worldFaceDragging || st.terrainSculpting)) {
          e.preventDefault();
          endDrag(null, true);
          return;
        }
        if (st.camView !== 'walk' || e.ctrlKey || e.metaKey || e.altKey || isEditableTarget(e.target)) return;
        var k = String(e.key || '').toLowerCase();
        var hit = true;
        if (k === 'w' || k === 'arrowup') st.walkKeys.w = true;
        else if (k === 's' || k === 'arrowdown') st.walkKeys.s = true;
        else if (k === 'a' || k === 'arrowleft') st.walkKeys.a = true;
        else if (k === 'd' || k === 'arrowright') st.walkKeys.d = true;
        else if (k === 'shift') st.walkKeys.shift = true;
        else hit = false;
        if (hit) {
          if (k.indexOf('arrow') === 0) e.preventDefault();
          ensureWalkLoop();
        }
      });

      window.addEventListener('keyup', function (e) {
        var k = String(e.key || '').toLowerCase();
        if (k === 'w' || k === 'arrowup') st.walkKeys.w = false;
        else if (k === 's' || k === 'arrowdown') st.walkKeys.s = false;
        else if (k === 'a' || k === 'arrowleft') st.walkKeys.a = false;
        else if (k === 'd' || k === 'arrowright') st.walkKeys.d = false;
        else if (k === 'shift') st.walkKeys.shift = false;
      });

      canvas.addEventListener('wheel', function (e) {
        e.preventDefault();
        if (st.camView === 'walk') {
          var step = e.deltaY < 0 ? 48.0 : -48.0;
          requestWalkStep(step, 0.0);
          return;
        }
        var factor = e.deltaY > 0 ? 1.10 : 0.90;
        var maxDist = st.worldActive ? 8000.0 : 1600.0;
        st.dist = Math.max(24.0, Math.min(maxDist, st.dist * factor));
        updateFooter();
        requestFrame();
      }, { passive: false });

      var passSel = byId('viewportPassSelect');
      if (passSel) {
        passSel.addEventListener('change', function () {
          setDebugMode(parseInt(passSel.value, 10));
        });
      }
      var camSel = byId('viewportCameraSelect');
      if (camSel) {
        camSel.addEventListener('change', function () { setCameraPreset(camSel.value); });
      }

      var tabstrip = byId('domainTabstrip');
      if (tabstrip) {
        tabstrip.addEventListener('click', function (e) {
          var tab = e.target && e.target.closest ? e.target.closest('[data-domain]') : null;
          if (!tab) return;
          var dom = tab.getAttribute('data-domain');
          if (dom === 'world') {
            activateWorldCameraFrame(true);
            postHost({ cmd: 'viewportSetWorldActive', active: true });
            requestFrame();
          } else if (st.worldActive) {
            activateWorldCameraFrame(false);
            postHost({ cmd: 'viewportSetWorldActive', active: false });
            requestFrame();
          }
        });
      }

      var overlayBtns = { btnVpGrid: 'grid', btnVpBounds: 'bounds', btnVpWire: 'wire', btnVpSockets: 'sockets' };
      Object.keys(overlayBtns).forEach(function (id) {
        var b = byId(id);
        if (b) b.addEventListener('click', function () { toggleOverlay(overlayBtns[id]); });
      });

      var resetBtn = byId('btnResetCamera');
      if (resetBtn) resetBtn.addEventListener('click', resetCamera);

      var turnBtn = byId('btnTurntable');
      if (turnBtn) {
        turnBtn.addEventListener('click', function () {
          toggleTurntable();
        });
      }

      if (window.chrome && window.chrome.webview) {
        window.chrome.webview.addEventListener('message', function (ev) {
          onHostMessage(ev.data);
        });
      }

      var stage = byId('viewportStageWrap');
      if (stage && typeof ResizeObserver !== 'undefined') {
        var resizeTimer = 0;
        new ResizeObserver(function () {
          clearTimeout(resizeTimer);
          resizeTimer = setTimeout(function () { requestFrame(); }, 40);
        }).observe(stage);
      } else {
        window.addEventListener('resize', function () { requestFrame(); });
      }
    }

    function getStats() {
      return {
        framesRendered: st.framesRendered,
        debugMode: st.debugMode,
        passName: PASS_NAMES[st.debugMode] || 'Lit PBR',
        camView: st.camView,
        overlays: { grid: st.overlays.grid, bounds: st.overlays.bounds, wire: st.overlays.wire, sockets: st.overlays.sockets },
        source: st.lastSource,
        tris: st.lastTris,
        surfaces: st.lastSurfaces,
        nonBlank: st.lastNonBlank,
        checksum: st.lastChecksum,
        turntable: st.turntable,
        previewFrame: st.previewFrame,
        previewTotalFrames: st.previewTotalFrames,
        activeGizmo: st.activeGizmo,
        gizmoCount: st.gizmos.length,
        worldActive: st.worldActive,
        worldTool: st.worldTool,
        worldRoomName: st.worldRoomName,
        worldSelectedId: st.worldSelectedId,
        walkEye: st.walkEye.slice(),
        composerDomain: st.composerDomain
      };
    }

    bindEvents();
    updateFooter();

    var api = {
      requestFrame: requestFrame,
      setDebugMode: setDebugMode,
      setCameraView: setCameraView,
      setCameraPreset: setCameraPreset,
      setOverlay: setOverlay,
      toggleOverlay: toggleOverlay,
      toggleTurntable: toggleTurntable,
      setTurntable: setTurntable,
      resetCamera: resetCamera,
      setTargetAsset: setTargetAsset,
      setSplitPreview: setSplitPreview,
      setPreviewFrame: setPreviewFrame,
      listGizmos: listGizmos,
      setWorldTool: setWorldTool,
      setWorldScene: setWorldScene,
      setComposerOverlay: setComposerOverlay,
      setScaleRefs: setScaleRefs,
      getStats: getStats
    };
    activeInstance = api;
    if (typeof window !== 'undefined') {
      window.DoomforgeViewport = api;
    }
    return api;
  }

  return {
    create: create,
    PASS_NAMES: PASS_NAMES,
    CAMERA_PRESETS: CAMERA_PRESETS,
    setPreviewFrame: function (frame, totalFrames) {
      return activeInstance ? activeInstance.setPreviewFrame(frame, totalFrames) : Promise.resolve(null);
    },
    setWorldTool: function (mode, opts) {
      return activeInstance ? activeInstance.setWorldTool(mode, opts) : Promise.resolve(null);
    },
    setWorldScene: function (previewObj) {
      return activeInstance ? activeInstance.setWorldScene(previewObj) : Promise.resolve(null);
    },
    setComposerOverlay: function (domain, previewObj) {
      return activeInstance ? activeInstance.setComposerOverlay(domain, previewObj) : Promise.resolve(null);
    },
    setScaleRefs: function (flags) {
      return activeInstance ? activeInstance.setScaleRefs(flags) : Promise.resolve(null);
    },
    setCameraPreset: function (preset) {
      return activeInstance ? activeInstance.setCameraPreset(preset) : Promise.resolve(null);
    }
  };
})();
