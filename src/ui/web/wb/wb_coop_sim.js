/* wb_coop_sim.js -- Interactive 2D Tactical Arena & 2-Peer Co-op Simulator for Doomforge.
 * Renders Host (P1), draggable Guest (P2), active Demon(s) with aggro tethers, facing wedges,
 * pulsing Glory Kill highlight ring when staggered, live projectiles, 0x32 wire budget meter,
 * Host-vs-Guest parity oracle, fault-injection buttons, and scrubbable tick history.
 * Pure 7-bit ASCII. Styled strictly with studio.css tokens (zero hardcoded hex colors).
 */
window.DfCoopSim = (function () {
  'use strict';

  var pane = null;
  var postFn = null;
  var canvas = null;
  var ctx = null;
  var history = [];
  var curSnap = null;
  var playing = false;
  var playTimer = 0;
  var draggingP2 = false;
  var worldW = 960;
  var worldH = 640;

  function byId(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function ensureStyles() {
    if (byId('wb-coop-sim-styles')) return;
    var st = document.createElement('style');
    st.id = 'wb-coop-sim-styles';
    st.textContent = [
      '#coopSimPane.df-cs-grid { display:grid; grid-template-columns:minmax(0, 1fr) 296px; gap:0; height:100%; min-height:0; padding:0; }',
      '.df-cs-arena-col { display:flex; flex-direction:column; min-width:0; min-height:0; border-right:1px solid var(--border); background:var(--field); }',
      '.df-cs-bar { display:flex; align-items:center; gap:6px; padding:4px 8px; border-bottom:1px solid var(--border); background:var(--chrome); flex:none; }',
      '.df-cs-bar .mono { font-size:11px; color:var(--muted); font-variant-numeric:tabular-nums; }',
      '.df-cs-canvas-wrap { position:relative; flex:1 1 0; min-height:140px; overflow:hidden; }',
      '#coopArenaCanvas { width:100%; height:100%; display:block; cursor:grab; }',
      '#coopArenaCanvas.dragging { cursor:grabbing; }',
      '.df-cs-scrub { display:flex; align-items:center; gap:8px; padding:3px 8px; border-top:1px solid var(--border); background:var(--chrome); font-size:11px; color:var(--muted); }',
      '.df-cs-scrub input[type="range"] { flex:1 1 auto; height:14px; accent-color:var(--accent); }',
      '.df-cs-tel-col { display:flex; flex-direction:column; min-width:0; min-height:0; overflow-y:auto; background:var(--panel); }',
      '.df-cs-sec { padding:7px 10px; border-bottom:1px solid var(--border); display:flex; flex-direction:column; gap:5px; }',
      '.df-cs-sec-head { display:flex; align-items:center; justify-content:space-between; gap:6px; font-size:10.5px; font-weight:600; text-transform:uppercase; letter-spacing:0.04em; color:var(--muted); }',
      '.df-cs-pill { display:inline-flex; align-items:center; padding:1px 6px; font-size:10px; font-weight:600; border:1px solid var(--border); }',
      '.df-cs-pill.ok { color:var(--okText); background:var(--okBg); border-color:transparent; }',
      '.df-cs-pill.err { color:var(--dangerText); background:var(--dangerBg); border-color:transparent; }',
      '.df-cs-meter { height:6px; width:100%; background:var(--border); overflow:hidden; }',
      '.df-cs-meter > div { height:100%; background:var(--asset-teal); transition:width 0.12s linear; }',
      '.df-cs-meter.warn > div { background:var(--warnText); }',
      '.df-cs-kv { display:grid; grid-template-columns:1fr auto; gap:2px 8px; font-size:11px; font-variant-numeric:tabular-nums; }',
      '.df-cs-kv span { color:var(--muted); }',
      '.df-cs-kv strong { color:var(--text); font-family:Consolas, monospace; font-weight:600; }',
      '.df-cs-actions { display:flex; flex-wrap:wrap; gap:4px; }',
      '.df-cs-diags { display:flex; flex-direction:column; gap:3px; font-size:10.5px; color:var(--muted); max-height:76px; overflow-y:auto; }',
      '.df-cs-diag-err { color:var(--dangerText); }'
    ].join('\n');
    document.head.appendChild(st);
  }

  function cssVar(name, fallback) {
    var v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  }

  function toCanvas(wx, wy, w, h) {
    return {
      x: (wx / worldW + 0.5) * w,
      y: (0.5 - wy / worldH) * h
    };
  }

  function toWorld(cx, cy, w, h) {
    return {
      x: (cx / w - 0.5) * worldW,
      y: (0.5 - cy / h) * worldH
    };
  }

  function drawArena() {
    if (!canvas) return;
    var rect = canvas.getBoundingClientRect();
    var w = Math.max(240, Math.round(rect.width || 600));
    var h = Math.max(120, Math.round(rect.height || 180));
    var dpr = window.devicePixelRatio || 1;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }
    ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    var bg = cssVar('--field', '#141518');
    var gridCol = cssVar('--border', '#2c2f36');
    var textCol = cssVar('--text', '#e6e8ec');
    var mutedCol = cssVar('--muted', '#9aa0ac');
    var teal = cssVar('--asset-teal', '#38b2ac');
    var blue = cssVar('--asset-blue', '#4a9eff');
    var rust = cssVar('--asset-rust', '#e06c4e');
    var gold = cssVar('--asset-gold', '#e5a93c');
    var danger = cssVar('--danger', '#e5534b');

    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, w, h);

    /* Top-down tactical grid */
    ctx.strokeStyle = gridCol;
    ctx.globalAlpha = 0.45;
    ctx.lineWidth = 1;
    for (var gx = -480; gx <= 480; gx += 120) {
      var p0 = toCanvas(gx, -320, w, h);
      var p1 = toCanvas(gx, 320, w, h);
      ctx.beginPath(); ctx.moveTo(p0.x, p0.y); ctx.lineTo(p1.x, p1.y); ctx.stroke();
    }
    for (var gy = -240; gy <= 240; gy += 120) {
      var q0 = toCanvas(-480, gy, w, h);
      var q1 = toCanvas(480, gy, w, h);
      ctx.beginPath(); ctx.moveTo(q0.x, q0.y); ctx.lineTo(q1.x, q1.y); ctx.stroke();
    }
    ctx.globalAlpha = 1;

    var snap = curSnap;
    if (!snap || !Array.isArray(snap.entities) || !snap.entities.length) {
      ctx.fillStyle = mutedCol;
      ctx.font = '12px "Segoe UI", system-ui, sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText('Click Start / Reset to launch the 2-Peer Co-op Tactical Arena.', w / 2, h / 2);
      return;
    }

    var entById = {};
    snap.entities.forEach(function (e) { entById[e.id] = e; });

    /* Aggro tether lines */
    snap.entities.forEach(function (e) {
      if (e.isPlayer || !e.targetId || !entById[e.targetId] || e.hp <= 0) return;
      var a = toCanvas(e.x, e.y, w, h);
      var b = toCanvas(entById[e.targetId].x, entById[e.targetId].y, w, h);
      ctx.save();
      ctx.setLineDash([4, 4]);
      ctx.strokeStyle = e.staggered ? gold : rust;
      ctx.globalAlpha = 0.55;
      ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
      ctx.restore();
    });

    /* Projectiles */
    (snap.projectiles || []).forEach(function (pr) {
      var pp = toCanvas(pr.x, pr.y, w, h);
      ctx.fillStyle = gold;
      ctx.beginPath(); ctx.arc(pp.x, pp.y, 3.5, 0, Math.PI * 2); ctx.fill();
    });

    /* Entities */
    snap.entities.forEach(function (e) {
      var pt = toCanvas(e.x, e.y, w, h);
      var rad = e.isPlayer ? 11 : 15;
      var col = e.isPlayer ? (e.slot === 0 ? teal : blue) : (e.hp <= 0 ? mutedCol : rust);

      /* Pulsing Glory Kill highlight ring when staggered & enabled */
      if (!e.isPlayer && e.staggered && e.gkHighlight && e.hp > 0) {
        var pulse = 0.55 + 0.45 * Math.sin(Date.now() * 0.01);
        ctx.save();
        ctx.strokeStyle = gold;
        ctx.globalAlpha = pulse;
        ctx.lineWidth = 3;
        ctx.beginPath(); ctx.arc(pt.x, pt.y, rad + 6, 0, Math.PI * 2); ctx.stroke();
        ctx.restore();
      }

      /* Facing wedge */
      if (e.hp > 0) {
        var ang = -(Number(e.yaw || 0) * Math.PI / 180);
        ctx.fillStyle = col;
        ctx.globalAlpha = 0.22;
        ctx.beginPath();
        ctx.moveTo(pt.x, pt.y);
        ctx.arc(pt.x, pt.y, rad + 14, ang - 0.38, ang + 0.38);
        ctx.closePath();
        ctx.fill();
        ctx.globalAlpha = 1;
      }

      ctx.fillStyle = col;
      ctx.beginPath(); ctx.arc(pt.x, pt.y, rad, 0, Math.PI * 2); ctx.fill();
      if (!e.modelOk) {
        ctx.strokeStyle = danger;
        ctx.lineWidth = 2.5;
        ctx.stroke();
      }

      /* HP bar */
      if (e.maxHp > 0 && e.hp >= 0) {
        var bw = 36, bh = 4;
        var ratio = Math.max(0, Math.min(1, e.hp / e.maxHp));
        ctx.fillStyle = gridCol;
        ctx.fillRect(pt.x - bw / 2, pt.y - rad - 9, bw, bh);
        ctx.fillStyle = e.staggered ? gold : col;
        ctx.fillRect(pt.x - bw / 2, pt.y - rad - 9, bw * ratio, bh);
      }

      /* Label */
      ctx.fillStyle = textCol;
      ctx.font = '10.5px Consolas, monospace';
      ctx.textAlign = 'center';
      var lbl = e.isPlayer ? (e.slot === 0 ? 'Host P1' : 'Guest P2 (drag)') : (e.anim || 'demon');
      ctx.fillText(lbl, pt.x, pt.y + rad + 12);
    });
  }

  function renderTelemetry() {
    var snap = curSnap;
    var read = byId('csTickReadout');
    var scrub = byId('csScrubRange');
    if (read) {
      read.textContent = snap ? ('Tick ' + snap.tick + ' (' + Number(snap.timeS || 0).toFixed(2) + 's)') : 'Tick 0 (0.00s)';
    }
    if (scrub) {
      scrub.max = String(Math.max(0, history.length - 1));
      if (history.length > 0 && !scrub.matches(':active')) scrub.value = String(history.length - 1);
    }

    var pill = byId('csParityPill');
    if (pill) {
      var ok = !snap || snap.parityOk !== false;
      pill.className = 'df-cs-pill ' + (ok ? 'ok' : 'err');
      pill.textContent = ok ? '100% Synced' : 'DESYNC HAZARD';
    }

    var wire = (snap && snap.wire) || { sent: 0, dropped: 0, reordered: 0, bytesThisWindow: 0, maxWindowBytes: 4000, maxMsgBytes: 1024, lossPct: 0 };
    var wPct = Math.min(100, Math.round((wire.bytesThisWindow / Math.max(1, wire.maxWindowBytes)) * 100));
    var wm = byId('csWireMeter');
    if (wm) {
      wm.className = 'df-cs-meter' + (wPct >= 75 ? ' warn' : '');
      wm.firstElementChild.style.width = wPct + '%';
    }
    var wkv = byId('csWireKv');
    if (wkv) {
      wkv.innerHTML =
        '<span>0x32 Window</span><strong>' + wire.bytesThisWindow + ' / ' + wire.maxWindowBytes + ' B</strong>' +
        '<span>Sent / Drop / Reord</span><strong>' + wire.sent + ' / ' + wire.dropped + ' / ' + wire.reordered + '</strong>' +
        '<span>Max Packet / Loss</span><strong>' + wire.maxMsgBytes + ' B / ' + (wire.lossPct || 0) + '%</strong>';
    }

    var dkv = byId('csDemonKv');
    if (dkv && snap && Array.isArray(snap.entities)) {
      var d = snap.entities.find(function (e) { return !e.isPlayer; });
      if (d) {
        dkv.innerHTML =
          '<span>State / Anim</span><strong>' + esc(d.anim) + '</strong>' +
          '<span>Target Peer</span><strong>P' + (d.targetId || 1) + '</strong>' +
          '<span>HP / Max</span><strong>' + Math.round(d.hp) + ' / ' + Math.round(d.maxHp) + '</strong>' +
          '<span>Stagger / GK Glow</span><strong>' + (d.staggered ? 'YES' : 'no') + ' / ' + (d.gkHighlight ? 'ON' : 'OFF') + '</strong>';
      }
    }

    var diagEl = byId('csDiagList');
    if (diagEl) {
      var ds = (snap && snap.diagnostics) || [];
      if (!ds.length) {
        diagEl.innerHTML = '<span>No co-op parity faults detected.</span>';
      } else {
        diagEl.innerHTML = ds.map(function (t) {
          var isErr = /DESYNC|ERROR|MISSING|L6_/i.test(t);
          return '<div class="' + (isErr ? 'df-cs-diag-err' : '') + '">' + esc(t) + '</div>';
        }).join('');
      }
    }
  }

  function post(payload) {
    if (typeof postFn === 'function') postFn(payload);
  }

  function setPlaying(on) {
    playing = !!on;
    var btn = byId('csBtnPlay');
    if (btn) btn.textContent = playing ? 'Pause' : 'Play';
    if (playTimer) { clearInterval(playTimer); playTimer = 0; }
    if (playing) {
      playTimer = setInterval(function () {
        post({ cmd: 'simSessionStep', ticks: 6 });
      }, 100);
    }
  }

  function buildMarkup() {
    pane.className = 'df-debugger df-cs-grid';
    pane.innerHTML =
      '<div class="df-cs-arena-col">' +
        '<div class="df-cs-bar">' +
          '<button type="button" class="btn st-btn small" id="csBtnStart">Start / Reset</button>' +
          '<button type="button" class="btn st-btn small" id="csBtnPlay">Play</button>' +
          '<button type="button" class="btn st-btn small" id="csBtnStep1">+1 Tick</button>' +
          '<button type="button" class="btn st-btn small" id="csBtnStep15">+15 Ticks</button>' +
          '<button type="button" class="btn st-btn small" id="btnRunOfflineSim" title="Run 300-tick Host/Client co-op simulation (F5)">Run 300 Ticks</button>' +
          '<span class="spacer"></span>' +
          '<span class="mono" id="csTickReadout">Tick 0 (0.00s)</span>' +
        '</div>' +
        '<div class="df-cs-canvas-wrap"><canvas id="coopArenaCanvas" aria-label="2D tactical co-op simulator arena"></canvas></div>' +
        '<div class="df-cs-scrub">' +
          '<span>Timeline</span>' +
          '<input type="range" id="csScrubRange" min="0" max="0" value="0" aria-label="Scrub simulation history">' +
          '<span>Drag Guest P2 to test targeting</span>' +
        '</div>' +
      '</div>' +
      '<div class="df-cs-tel-col">' +
        '<div class="df-cs-sec">' +
          '<div class="df-cs-sec-head"><span>Host vs Guest Parity</span><span class="df-cs-pill ok" id="csParityPill">100% Synced</span></div>' +
          '<div class="df-cs-diags" id="csDiagList"><span>Run simulation to verify Host-Guest render model parity.</span></div>' +
        '</div>' +
        '<div class="df-cs-sec">' +
          '<div class="df-cs-sec-head"><span>0x32 Wire Budget</span></div>' +
          '<div class="df-cs-meter" id="csWireMeter"><div style="width:0%"></div></div>' +
          '<div class="df-cs-kv" id="csWireKv"><span>0x32 Window</span><strong>0 / 4000 B</strong></div>' +
        '</div>' +
        '<div class="df-cs-sec">' +
          '<div class="df-cs-sec-head"><span>Active Demon State</span></div>' +
          '<div class="df-cs-kv" id="csDemonKv"><span>State / Anim</span><strong>idle</strong></div>' +
        '</div>' +
        '<div class="df-cs-sec">' +
          '<div class="df-cs-sec-head"><span>Fault &amp; Combat Injection</span></div>' +
          '<div class="df-cs-actions">' +
            '<button type="button" class="btn st-btn small" data-cs-inj="damage">Deal 25% Dmg</button>' +
            '<button type="button" class="btn st-btn small" data-cs-inj="force_stagger">Force Stagger</button>' +
            '<button type="button" class="btn st-btn small" data-cs-inj="glory_kill">Glory Kill</button>' +
            '<button type="button" class="btn st-btn small" data-cs-inj="late_join_guest">Late-Join P2</button>' +
            '<button type="button" class="btn st-btn small" data-cs-inj="loss_toggle">Toggle 15% Loss</button>' +
          '</div>' +
        '</div>' +
        '<div id="simSummaryBody" hidden></div>' +
        '<div id="simMetricsBody" hidden></div>' +
      '</div>';

    canvas = byId('coopArenaCanvas');
    byId('csBtnStart').addEventListener('click', function () {
      history = [];
      setPlaying(false);
      post({ cmd: 'simSessionStart', peers: 2 });
    });
    byId('csBtnPlay').addEventListener('click', function () {
      if (!curSnap) post({ cmd: 'simSessionStart', peers: 2 });
      setPlaying(!playing);
    });
    byId('csBtnStep1').addEventListener('click', function () {
      if (!curSnap) post({ cmd: 'simSessionStart', peers: 2 });
      else post({ cmd: 'simSessionStep', ticks: 1 });
    });
    byId('csBtnStep15').addEventListener('click', function () {
      if (!curSnap) post({ cmd: 'simSessionStart', peers: 2 });
      else post({ cmd: 'simSessionStep', ticks: 15 });
    });
    byId('csScrubRange').addEventListener('input', function () {
      var idx = parseInt(this.value, 10) || 0;
      if (history[idx]) {
        curSnap = history[idx];
        drawArena();
        renderTelemetry();
      }
    });
    pane.querySelectorAll('[data-cs-inj]').forEach(function (b) {
      b.addEventListener('click', function () {
        if (!curSnap) post({ cmd: 'simSessionStart', peers: 2 });
        post({ cmd: 'simSessionInject', action: b.getAttribute('data-cs-inj') });
      });
    });

    /* Drag Guest P2 in arena */
    canvas.addEventListener('mousedown', function (e) {
      if (!curSnap) return;
      var rect = canvas.getBoundingClientRect();
      var p2 = (curSnap.entities || []).find(function (x) { return x.isPlayer && x.slot === 1; });
      if (!p2) return;
      var pp = toCanvas(p2.x, p2.y, rect.width, rect.height);
      var dx = (e.clientX - rect.left) - pp.x;
      var dy = (e.clientY - rect.top) - pp.y;
      if (dx * dx + dy * dy <= 24 * 24) {
        draggingP2 = true;
        canvas.classList.add('dragging');
      }
    });
    window.addEventListener('mousemove', function (e) {
      if (!draggingP2 || !canvas) return;
      var rect = canvas.getBoundingClientRect();
      var wpos = toWorld(e.clientX - rect.left, e.clientY - rect.top, rect.width, rect.height);
      post({ cmd: 'simSessionMovePlayer', slot: 1, x: Math.round(wpos.x), y: Math.round(wpos.y) });
    });
    window.addEventListener('mouseup', function () {
      if (!draggingP2) return;
      draggingP2 = false;
      if (canvas) canvas.classList.remove('dragging');
    });

    drawArena();
  }

  function mount(hostPostFn) {
    postFn = hostPostFn;
    pane = byId('coopSimPane');
    if (!pane) return;
    ensureStyles();
    buildMarkup();
  }

  function onHostMessage(msg) {
    if (!msg) return;
    if (msg.kind === 'simSessionSnapshot') {
      starting = false;
      curSnap = msg;
      history.push(msg);
      if (history.length > 240) history.shift();
      drawArena();
      renderTelemetry();
    } else if (msg.kind === 'simResult') {
      if (!curSnap) post({ cmd: 'simSessionStart', peers: 2 });
    }
  }

  var starting = false;
  function ensureStarted() {
    if (!curSnap && !starting) {
      starting = true;
      post({ cmd: 'simSessionStart', peers: 2 });
    }
  }

  return {
    mount: mount,
    onHostMessage: onHostMessage,
    ensureStarted: ensureStarted,
    redraw: drawArena
  };
})();
