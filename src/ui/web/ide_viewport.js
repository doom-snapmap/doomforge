/* ide_viewport.js -- Interactive 3D viewport controller streaming binary RGBA8 frames
 * from C++ (/api/viewport.rgba -> df_render_viewport_rgba + software Z-buffer fallback)
 * across all 6 idTech 6 debug render passes. Pure 7-bit ASCII.
 */
var DfIdeViewport = (function () {
  'use strict';

  var PASS_NAMES = [
    'Lit PBR',
    'Alpha/Backface Hazard',
    'Emissive HDR',
    'BCM8 Collision',
    'AAS2 Nav',
    'Wireframe/UV'
  ];

  function create(opts) {
    var canvas = opts.canvas;
    var ctx = canvas ? canvas.getContext('2d', { willReadFrequently: true }) : null;
    var st = {
      yawDeg: -41.0,
      pitchDeg: 20.0,
      dist: 148.0,
      target: [0.0, 0.0, 36.0],
      fov: 50.0,
      debugMode: 0,
      timeS: 0.0,
      turntable: false,
      targetAsset: '',
      splitPreview: false,
      inFlight: false,
      queued: false,
      framesRendered: 0,
      lastSource: 'pending',
      lastNonBlank: false,
      lastChecksum: 0,
      dragging: false,
      dragPan: false,
      lastX: 0,
      lastY: 0,
      rafId: 0,
      waiters: []
    };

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
      var w = Math.max(160, Math.min(1280, Math.round(rect.width || canvas.width || 640)));
      var h = Math.max(120, Math.min(860, Math.round(rect.height || canvas.height || 400)));
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      return { w: w, h: h };
    }

    function updateHud(eye) {
      var backendEl = document.getElementById('viewportBackendPill');
      var camEl = document.getElementById('viewportCamReadout');
      var passEl = document.getElementById('viewportPassLabel');
      if (backendEl) {
        backendEl.textContent = st.lastSource === 'd3d11' ? 'D3D11 .rp GPU' : 'D3D11 / 3D Stage';
      }
      if (camEl && eye) {
        camEl.textContent = 'Eye (' + Math.round(eye[0]) + ', ' + Math.round(eye[1]) + ', ' + Math.round(eye[2]) + ')';
      }
      if (passEl) {
        passEl.textContent = 'Pass: ' + (PASS_NAMES[st.debugMode] || 'Lit PBR');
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
      ctx.save();
      ctx.strokeStyle = '#e0b552';
      ctx.lineWidth = 2;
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
      updateHud(eye);

      var url = '/api/viewport.rgba?w=' + dims.w + '&h=' + dims.h +
                '&ex=' + eye[0].toFixed(2) + '&ey=' + eye[1].toFixed(2) + '&ez=' + eye[2].toFixed(2) +
                '&tx=' + st.target[0].toFixed(2) + '&ty=' + st.target[1].toFixed(2) + '&tz=' + st.target[2].toFixed(2) +
                '&fov=' + st.fov.toFixed(1) + '&mode=' + st.debugMode +
                '&t=' + st.timeS.toFixed(3) + '&asset=' + encodeURIComponent(st.targetAsset || '');

      return new Promise(function (resolve) {
        st.waiters.push(resolve);
        fetch(url, { cache: 'no-store' })
          .then(function (resp) {
            var src = resp.headers.get('X-Viewport-Source') || 'procedural_fallback';
            var rw = parseInt(resp.headers.get('X-Viewport-Width') || String(dims.w), 10);
            var rh = parseInt(resp.headers.get('X-Viewport-Height') || String(dims.h), 10);
            return resp.arrayBuffer().then(function (buf) {
              return { buf: buf, src: src, w: rw, h: rh, eye: eye };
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
              st.lastNonBlank = sample.nonBlank;
              st.lastChecksum = sample.checksum;
              st.framesRendered++;
              updateHud(res.eye);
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
      var m = Math.max(0, Math.min(5, parseInt(mode, 10) || 0));
      st.debugMode = m;
      var btns = document.querySelectorAll('#debugModeBar [data-debug-mode]');
      for (var i = 0; i < btns.length; i++) {
        var bm = parseInt(btns[i].getAttribute('data-debug-mode'), 10);
        btns[i].classList.toggle('active', bm === m);
      }
      return requestFrame();
    }

    function resetCamera() {
      st.yawDeg = -41.0;
      st.pitchDeg = 20.0;
      st.dist = 148.0;
      st.target = [0.0, 0.0, 36.0];
      return requestFrame();
    }

    function setTargetAsset(relPath) {
      st.targetAsset = String(relPath || '');
      return requestFrame();
    }

    function setSplitPreview(on) {
      st.splitPreview = !!on;
      var badge = document.getElementById('viewportSplitBadge');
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
          var panScale = st.dist * 0.0022;
          st.target[0] += Math.sin(yaw) * dx * panScale;
          st.target[1] -= Math.cos(yaw) * dx * panScale;
          st.target[2] += dy * panScale;
        } else {
          st.yawDeg -= dx * 0.45;
          st.pitchDeg = Math.max(-78.0, Math.min(82.0, st.pitchDeg + dy * 0.35));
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
        st.dist = Math.max(28.0, Math.min(640.0, st.dist * factor));
        requestFrame();
      }, { passive: false });

      var modeBar = document.getElementById('debugModeBar');
      if (modeBar) {
        modeBar.addEventListener('click', function (e) {
          var btn = e.target && e.target.closest ? e.target.closest('[data-debug-mode]') : null;
          if (!btn) return;
          setDebugMode(parseInt(btn.getAttribute('data-debug-mode'), 10));
        });
      }

      var resetBtn = document.getElementById('btnResetCamera');
      if (resetBtn) resetBtn.addEventListener('click', resetCamera);

      var turnBtn = document.getElementById('btnTurntable');
      if (turnBtn) {
        turnBtn.addEventListener('click', function () {
          st.turntable = !st.turntable;
          turnBtn.setAttribute('aria-pressed', st.turntable ? 'true' : 'false');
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
        });
      }

      window.addEventListener('resize', function () { requestFrame(); });
    }

    function getStats() {
      return {
        framesRendered: st.framesRendered,
        debugMode: st.debugMode,
        passName: PASS_NAMES[st.debugMode] || 'Lit PBR',
        source: st.lastSource,
        nonBlank: st.lastNonBlank,
        checksum: st.lastChecksum
      };
    }

    bindEvents();

    return {
      requestFrame: requestFrame,
      setDebugMode: setDebugMode,
      resetCamera: resetCamera,
      setTargetAsset: setTargetAsset,
      setSplitPreview: setSplitPreview,
      getStats: getStats
    };
  }

  return { create: create, PASS_NAMES: PASS_NAMES };
})();
