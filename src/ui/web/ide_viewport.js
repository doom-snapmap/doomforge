/* ide_viewport.js -- Interactive 3D viewport controller streaming binary RGBA8 frames
 * from C++ (/api/viewport.rgba -> D3D11 or the supersampled studio stage) with camera
 * view presets (Perspective, Front, Right, Top), 10 shading passes, gizmo overlay toggles
 * (Grid, Bounds, Wireframe, Sockets), interactive 3D spatial gizmo picking & axis/plane/radius
 * dragging (committed via gizmoApply so Ctrl+Z undoes spatial edits), timeline frame-scrub
 * pose articulation (DoomforgeViewport.setPreviewFrame), turntable orbit, frame/reset, and
 * a quiet flush stats footer (pass, source, active gizmo readout, tris, surfaces, camera).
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
    perspective: { label: 'Perspective', yaw: -41.0, pitch: 20.0, fov: 50.0, dist: 148.0 },
    front:       { label: 'Front',       yaw: 0.0,   pitch: 0.0,  fov: 18.0, dist: 420.0 },
    right:       { label: 'Right',       yaw: -90.0, pitch: 0.0,  fov: 18.0, dist: 420.0 },
    top:         { label: 'Top',         yaw: -90.0, pitch: 89.0, fov: 18.0, dist: 460.0 }
  };

  var activeInstance = null;

  function postHost(payload) {
    if (window.chrome && window.chrome.webview && window.chrome.webview.postMessage) {
      window.chrome.webview.postMessage(payload);
      return true;
    }
    return false;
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
      return !!(st.overlays.sockets || st.overlays.bounds || st.debugMode === 9);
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

    function computeEye() {
      var yaw = st.yawDeg * (Math.PI / 180.0);
      var pitch = st.pitchDeg * (Math.PI / 180.0);
      var cp = Math.cos(pitch);
      return [
        st.target[0] + st.dist * cp * Math.cos(yaw),
        st.target[1] + st.dist * cp * Math.sin(yaw),
        st.target[2] + st.dist * Math.sin(pitch)
      ];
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
      return {
        eye: computeEye(),
        target: [st.target[0], st.target[1], st.target[2]],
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
          : (st.lastSource === 'pending' ? '' : 'Preview rig');
      }
      var gizmoEl = ensureFooterSlot('vpStatGizmo');
      if (gizmoEl) {
        gizmoEl.textContent = (gizmosVisible() && st.activeGizmo && st.activeGizmo.label)
          ? st.activeGizmo.label
          : '';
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
        camEl.textContent = preset.label + '  ' + Math.round(st.fov) + ' deg  Dist ' + Math.round(st.dist);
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
      var eye = computeEye();

      var url = '/api/viewport.rgba?w=' + dims.w + '&h=' + dims.h +
                '&ex=' + eye[0].toFixed(2) + '&ey=' + eye[1].toFixed(2) + '&ez=' + eye[2].toFixed(2) +
                '&tx=' + st.target[0].toFixed(2) + '&ty=' + st.target[1].toFixed(2) + '&tz=' + st.target[2].toFixed(2) +
                '&fov=' + st.fov.toFixed(1) + '&mode=' + st.debugMode +
                '&grid=' + (st.overlays.grid ? 1 : 0) + '&bounds=' + (st.overlays.bounds ? 1 : 0) +
                '&wire=' + (st.overlays.wire ? 1 : 0) + '&sockets=' + (st.overlays.sockets ? 1 : 0) +
                '&t=' + st.timeS.toFixed(3) + '&f=' + st.previewFrame + '&tf=' + st.previewTotalFrames +
                '&asset=' + encodeURIComponent(st.targetAsset || '');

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

    function applyCameraDragDelta(dx, dy, isPan) {
      if (dx === 0 && dy === 0) return;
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
          st.fov = 50.0;
          st.dist = Math.min(st.dist, 220.0);
          var sel = byId('viewportCameraSelect');
          if (sel) sel.value = 'perspective';
        }
      }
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

    function dispatchHoverPick(clientX, clientY) {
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

    function syncCursor() {
      if (!canvas) return;
      if (st.gizmoDragging) {
        canvas.style.cursor = 'grabbing';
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
      if (m === 9) {
        postHost({ cmd: 'gizmoList', relPath: st.targetAsset || '' });
      }
      syncCursor();
      updateFooter();
      return requestFrame();
    }

    function setCameraView(view) {
      var preset = CAMERA_PRESETS[view] || CAMERA_PRESETS.perspective;
      st.camView = CAMERA_PRESETS[view] ? view : 'perspective';
      st.yawDeg = preset.yaw;
      st.pitchDeg = preset.pitch;
      st.fov = preset.fov;
      st.dist = preset.dist;
      st.target = [0.0, 0.0, 36.0];
      var sel = byId('viewportCameraSelect');
      if (sel && sel.value !== st.camView) sel.value = st.camView;
      updateFooter();
      return requestFrame();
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
      if (st.overlays[name] && (name === 'sockets' || name === 'bounds')) {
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
      return setCameraView(st.camView || 'perspective');
    }

    function setTargetAsset(relPath) {
      var next = String(relPath || '');
      var changed = (next !== st.targetAsset);
      st.targetAsset = next;
      if (changed) {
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
        try { canvas.setPointerCapture(e.pointerId); } catch (err) {}

        if (!wantPan && e.button === 0 && gizmosVisible() && sendGizmoPick('down', e.clientX, e.clientY)) {
          st.pickPending = true;
          st.dragging = false;
          st.gizmoDragging = false;
          return;
        }

        st.pickPending = false;
        st.gizmoDragging = false;
        st.dragging = true;
        st.dragPan = wantPan;
        st.lastX = e.clientX;
        st.lastY = e.clientY;
      });

      canvas.addEventListener('pointermove', function (e) {
        st.latestX = e.clientX;
        st.latestY = e.clientY;
        if (st.pickPending) {
          return;
        }
        if (st.gizmoDragging) {
          dispatchGizmoDrag(e.clientX, e.clientY);
          return;
        }
        if (!st.dragging) {
          if (gizmosVisible()) dispatchHoverPick(e.clientX, e.clientY);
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
        st.pointerDown = false;
        st.pickPending = false;
        st.queuedDragXY = null;
        if (st.dragging) st.dragging = false;
        if (st.gizmoDragging) {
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
        }
        if (wasGizmoDrag || e) {
          try { if (e) canvas.releasePointerCapture(e.pointerId); } catch (err) {}
        }
      }

      canvas.addEventListener('pointerup', function (e) { endDrag(e, false); });
      canvas.addEventListener('pointercancel', function (e) { endDrag(e, true); });
      canvas.addEventListener('pointerleave', function () {
        if (!st.pointerDown && !st.gizmoDragging && st.activeHandle !== 'none') {
          st.activeHandle = 'none';
          syncCursor();
        }
      });

      canvas.addEventListener('keydown', function (e) {
        if (e.key === 'Escape' && st.gizmoDragging) {
          e.preventDefault();
          endDrag(null, true);
        }
      });

      canvas.addEventListener('wheel', function (e) {
        e.preventDefault();
        var factor = e.deltaY > 0 ? 1.10 : 0.90;
        st.dist = Math.max(28.0, Math.min(1200.0, st.dist * factor));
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
        camSel.addEventListener('change', function () { setCameraView(camSel.value); });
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
        gizmoCount: st.gizmos.length
      };
    }

    bindEvents();
    updateFooter();

    var api = {
      requestFrame: requestFrame,
      setDebugMode: setDebugMode,
      setCameraView: setCameraView,
      setOverlay: setOverlay,
      toggleOverlay: toggleOverlay,
      toggleTurntable: toggleTurntable,
      setTurntable: setTurntable,
      resetCamera: resetCamera,
      setTargetAsset: setTargetAsset,
      setSplitPreview: setSplitPreview,
      setPreviewFrame: setPreviewFrame,
      listGizmos: listGizmos,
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
    }
  };
})();
