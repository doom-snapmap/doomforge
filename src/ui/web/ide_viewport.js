/* ide_viewport.js -- Interactive 3D viewport controller streaming binary RGBA8 frames
 * from C++ (/api/viewport.rgba -> D3D11 or the supersampled studio stage) with camera
 * view presets (Perspective, Front, Right, Top), 10 shading passes, gizmo overlay toggles
 * (Grid, Bounds, Wireframe, Sockets), turntable orbit, frame/reset, and a quiet flush
 * stats footer (pass, source, tris, surfaces, camera).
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
      rafId: 0,
      waiters: []
    };

    function byId(id) { return document.getElementById(id); }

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
                '&t=' + st.timeS.toFixed(3) + '&asset=' + encodeURIComponent(st.targetAsset || '');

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

    function setDebugMode(mode) {
      var m = Math.max(0, Math.min(9, parseInt(mode, 10) || 0));
      st.debugMode = m;
      var sel = byId('viewportPassSelect');
      if (sel && String(sel.value) !== String(m)) {
        sel.value = String(m);
      }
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
      st.targetAsset = String(relPath || '');
      return requestFrame();
    }

    function setSplitPreview(on) {
      st.splitPreview = !!on;
      var badge = byId('viewportSplitBadge');
      if (badge) badge.hidden = !st.splitPreview;
      return requestFrame();
    }

    function bindEvents() {
      if (!canvas) return;

      canvas.addEventListener('pointerdown', function (e) {
        st.dragging = true;
        st.dragPan = (e.button === 1 || e.button === 2 || e.shiftKey);
        st.lastX = e.clientX;
        st.lastY = e.clientY;
        try { canvas.setPointerCapture(e.pointerId); } catch (err) {}
      });

      canvas.addEventListener('pointermove', function (e) {
        if (!st.dragging) return;
        var dx = e.clientX - st.lastX;
        var dy = e.clientY - st.lastY;
        st.lastX = e.clientX;
        st.lastY = e.clientY;
        if (st.dragPan) {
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
      });

      function endDrag(e) {
        if (!st.dragging) return;
        st.dragging = false;
        try { canvas.releasePointerCapture(e.pointerId); } catch (err) {}
      }
      canvas.addEventListener('pointerup', endDrag);
      canvas.addEventListener('pointercancel', endDrag);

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
        turntable: st.turntable
      };
    }

    bindEvents();
    updateFooter();

    return {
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
      getStats: getStats
    };
  }

  return { create: create, PASS_NAMES: PASS_NAMES, CAMERA_PRESETS: CAMERA_PRESETS };
})();
