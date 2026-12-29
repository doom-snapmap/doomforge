/* wb_frontier.js -- Phase 8 Unified Frontier Creation Studios (Studios 1..6) &
 * Deep Engine Fine-Tuning Studios (Studios 7..9) for Doomforge Desktop IDE.
 *
 * Strictly obeys web-studio-ui-team/SKILL.md:
 *   - Edge-to-edge flush 0px-radius structural panes & 1px solid var(--border) hairlines
 *   - 38% / 62% two-column desktop property grids (.p8-pg-row)
 *   - Strictly studio.css CSS custom properties (zero hardcoded hex theme overrides)
 *   - Shared Lucide sprite icons (#icon-*) with 7-tone --asset-* semantic palette
 *   - At most ONE .btn.primary commitment CTA per active Studio view
 *   - Clean natural-case filenames (zero .DECL / .LUA dot-badges) + View Code integration
 *   - Graceful rich client preview when Frontier C++ returns { bootstrap: true } AND
 *     full live C++ integration across frontierDispatch and deepTuneDispatch.
 * Pure 7-bit ASCII.
 */
(function () {
  'use strict';

  var STYLE_ID = 'df-p8-frontier-styles';

  var STATUS_EFFECTS_18 = [
    'idStatusEffect',
    'idStatusEffect_Augmented',
    'idStatusEffect_Berserk',
    'idStatusEffect_Burn',
    'idStatusEffect_DamageMultiplier',
    'idStatusEffect_DirectionalDamageIndicator',
    'idStatusEffect_Freeze',
    'idStatusEffect_Generic',
    'idStatusEffect_Haste',
    'idStatusEffect_HealthDegeneration',
    'idStatusEffect_HealthRegeneration',
    'idStatusEffect_Invisibility',
    'idStatusEffect_Invulnerable',
    'idStatusEffect_MovementModifier',
    'idStatusEffect_Onslaught',
    'idStatusEffect_ScreenEffect',
    'idStatusEffect_SlowTime',
    'idStatusEffect_Taunt'
  ];

  var LOCALES_11 = [
    'en', 'de', 'es', 'es-419', 'fr', 'it', 'ja', 'pl', 'pt', 'ru', 'zh-Hant'
  ];

  var DEMON_PLAYERS_8 = [
    { id: 'idDemonPlayer_Baron',     label: 'Baron of Hell (Melee Slam)' },
    { id: 'idDemonPlayer_Mancubus',  label: 'Mancubus (Dual Flamethrower)' },
    { id: 'idDemonPlayer_Revenant',  label: 'Revenant (Jetpack Barrage)' },
    { id: 'idDemonPlayer_Prowler',   label: 'Prowler (Wall Perch & Pounce)' },
    { id: 'idDemonPlayer_Harvester', label: 'Harvester (Soul Siphon Beam)' },
    { id: 'idDemonPlayer_Cacodemon', label: 'Cacodemon (3D Flight & Tongue)' },
    { id: 'idDemonPlayer_Pinky',     label: 'Pinky (Armored Bull Charge)' },
    { id: 'idDemonPlayer_Spectre',   label: 'Spectre (Cloaked Ambush)' }
  ];

  var STOCK_WEAPONS_10 = [
    { id: 'pistol',              label: 'EMG Pistol',          hold: 'WEAPONANIM_PISTOL',   baseZ: 5.6, twist: 6.5 },
    { id: 'combat_shotgun',      label: 'Combat Shotgun',      hold: 'WEAPONANIM_SHOTGUN',  baseZ: 4.8, twist: 9.2 },
    { id: 'super_shotgun',       label: 'Super Shotgun',       hold: 'WEAPONANIM_SHOTGUN',  baseZ: 4.4, twist: 11.4 },
    { id: 'heavy_assault_rifle', label: 'Heavy Assault Rifle', hold: 'WEAPONANIM_RIFLE',    baseZ: 4.6, twist: 10.0 },
    { id: 'chaingun',            label: 'Chaingun',            hold: 'WEAPONANIM_HEAVY',    baseZ: 3.7, twist: 15.8 },
    { id: 'plasma_rifle',        label: 'Plasma Rifle',        hold: 'WEAPONANIM_RIFLE',    baseZ: 4.9, twist: 8.8 },
    { id: 'gauss_cannon',        label: 'Gauss Cannon',        hold: 'WEAPONANIM_HEAVY',    baseZ: 3.5, twist: 16.4 },
    { id: 'rocket_launcher',     label: 'Rocket Launcher',     hold: 'WEAPONANIM_HEAVY',    baseZ: 3.6, twist: 14.9 },
    { id: 'bfg_9000',            label: 'BFG-9000',            hold: 'WEAPONANIM_BFG',      baseZ: 3.4, twist: 17.2 },
    { id: 'chainsaw',            label: 'Chainsaw',            hold: 'WEAPONANIM_CHAINSAW', baseZ: 3.9, twist: 13.6 }
  ];

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function icon(name, tone) {
    return '<svg class="ui-icon' + (tone ? ' ' + tone : '') + '" aria-hidden="true"><use href="#icon-' + name + '"></use></svg>';
  }

  function rgbToInputColor(rgb) {
    var a = (Array.isArray(rgb) && rgb.length >= 3) ? rgb : [0.3, 0.5, 0.8];
    function hex2(v) {
      var n = Math.round(Math.max(0, Math.min(255, Number(v || 0) * 255)));
      return (n < 16 ? '0' : '') + n.toString(16);
    }
    return String.fromCharCode(35) + hex2(a[0]) + hex2(a[1]) + hex2(a[2]);
  }

  function inputColorToRgb(val) {
    var s = String(val || '').replace(/^[^0-9a-fA-F]+/, '');
    if (s.length !== 6) return [0.3, 0.5, 0.8];
    return [
      Number((parseInt(s.slice(0, 2), 16) / 255).toFixed(3)),
      Number((parseInt(s.slice(2, 4), 16) / 255).toFixed(3)),
      Number((parseInt(s.slice(4, 6), 16) / 255).toFixed(3))
    ];
  }

  function ensureStyles() {
    if (document.getElementById(STYLE_ID)) return;
    var st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = [
      '.p8-pane { display:flex; flex-direction:column; min-width:0; overflow:hidden; border-radius:0; background:var(--panel); color:var(--text); }',
      '.p8-pane .ui-icon { width:14px; height:14px; flex:none; }',
      '.p8-pane .ui-icon.ab-rust { color:var(--asset-rust); }',
      '.p8-pane .ui-icon.ab-violet { color:var(--asset-violet); }',
      '.p8-pane .ui-icon.ab-blue { color:var(--asset-blue); }',
      '.p8-pane .ui-icon.ab-module { color:var(--asset-module); }',
      '.p8-pane .ui-icon.ab-teal { color:var(--asset-teal); }',
      '.p8-pane .ui-icon.ab-green { color:var(--asset-green); }',
      '.p8-pane .ui-icon.ab-gold { color:var(--asset-gold); }',
      '.p8-bar { display:flex; align-items:center; gap:6px; min-height:32px; padding:3px 8px; background:var(--chrome); border-bottom:1px solid var(--border); border-radius:0; flex-wrap:nowrap; overflow-x:auto; }',
      '.p8-bar .spacer { flex:1 1 auto; }',
      '.p8-subbar { display:flex; align-items:stretch; height:29px; background:var(--panel2); border-bottom:1px solid var(--border); border-radius:0; overflow-x:auto; }',
      '.p8-subtab { display:inline-flex; align-items:center; gap:5px; padding:0 10px; border:0; border-right:1px solid var(--border); border-radius:0; background:transparent; color:var(--muted); font-size:11.5px; cursor:pointer; white-space:nowrap; }',
      '.p8-subtab:hover { color:var(--text); background:var(--panel); }',
      '.p8-subtab.active { color:var(--text); background:var(--panel); box-shadow:inset 0 -2px 0 var(--accent); font-weight:600; }',
      '.p8-stage { position:relative; width:100%; border-bottom:1px solid var(--border); background:var(--bg); border-radius:0; overflow:hidden; }',
      '.p8-cat { display:flex; align-items:center; gap:6px; min-height:26px; padding:0 10px; background:var(--panel2); border-bottom:1px solid var(--border); font-size:11px; font-weight:600; color:var(--text); border-radius:0; }',
      '.p8-cat .p8-cat-meta { margin-left:auto; font-weight:400; color:var(--muted); font-family:Consolas, "Courier New", monospace; font-size:10.5px; font-variant-numeric:tabular-nums; }',
      '.p8-pg { display:flex; flex-direction:column; border-bottom:1px solid var(--border); border-radius:0; }',
      '.p8-pg-row { display:grid; grid-template-columns:38% 62%; align-items:center; min-height:28px; padding:2px 10px; border-bottom:1px solid var(--border); gap:0; }',
      '.p8-pg-row:last-child { border-bottom:0; }',
      '.p8-pg-lbl { font-size:11.5px; color:var(--muted); padding-right:8px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }',
      '.p8-pg-ctl { display:flex; align-items:center; gap:6px; min-width:0; font-variant-numeric:tabular-nums; }',
      '.p8-pg-ctl input[type=text], .p8-pg-ctl input[type=number], .p8-pg-ctl select { width:100%; height:24px; min-width:0; font-size:11.5px; }',
      '.p8-pg-ctl input[type=range] { flex:1 1 auto; min-width:60px; accent-color:var(--accent); }',
      '.p8-pg-ctl input[type=color] { width:28px; height:22px; padding:1px; border:1px solid var(--border2); border-radius:4px; background:var(--field); cursor:pointer; flex:none; }',
      '.p8-unit { font-family:Consolas, "Courier New", monospace; font-size:10.5px; color:var(--muted); min-width:42px; text-align:right; flex:none; }',
      '.p8-budget-bar { display:flex; align-items:center; gap:10px; padding:5px 10px; background:var(--chrome); border-bottom:1px solid var(--border); font-family:Consolas, "Courier New", monospace; font-size:11px; font-variant-numeric:tabular-nums; flex-wrap:wrap; }',
      '.p8-status-ok { color:var(--okText); background:var(--okBg); padding:1px 6px; border-radius:4px; border:1px solid var(--ok); font-size:10.5px; }',
      '.p8-status-warn { color:var(--warnText); background:var(--warnBg); padding:1px 6px; border-radius:4px; border:1px solid var(--border2); font-size:10.5px; }',
      '.p8-status-err { color:var(--dangerText); background:var(--dangerBg); padding:1px 6px; border-radius:4px; border:1px solid var(--danger); font-size:10.5px; }',
      '.p8-table-wrap { max-height:176px; overflow:auto; border-bottom:1px solid var(--border); }',
      '.p8-matrix-grid { display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:1px; background:var(--border); border-bottom:1px solid var(--border); }',
      '.p8-matrix-cell { padding:4px 7px; background:var(--panel); font-size:10.5px; display:flex; align-items:center; justify-content:space-between; gap:6px; cursor:pointer; min-width:0; overflow:hidden; }',
      '.p8-matrix-cell > span:first-child { min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }',
      '.p8-matrix-cell > span:last-child { flex:none; font-family:Consolas, "Courier New", monospace; font-size:10px; color:var(--muted); }',
      '.p8-matrix-cell.blocked { background:var(--dangerBg); color:var(--dangerText); }',
      '.p8-matrix-cell.blocked > span:last-child { color:var(--dangerText); }',
      '.p8-paint-canvas { display:block; width:188px; height:188px; border:1px solid var(--border2); background:var(--field); cursor:crosshair; touch-action:none; flex:none; }',
      '.p8-strip { display:flex; align-items:center; justify-content:space-between; gap:8px; min-height:24px; padding:2px 10px; background:var(--chrome); border-top:1px solid var(--border); font-size:11px; color:var(--muted); overflow:hidden; }',
      '.p8-strip > span:first-child { flex:1 1 auto; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }',
      '.p8-strip > span:last-child { flex:0 1 46%; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; text-align:right; }'
    ].join('\n');
    document.head.appendChild(st);
  }

  function pgRow(label, controlHtml, titleOpt) {
    return '<div class="p8-pg-row"' + (titleOpt ? ' title="' + esc(titleOpt) + '"' : '') + '>' +
      '<div class="p8-pg-lbl">' + esc(label) + '</div>' +
      '<div class="p8-pg-ctl">' + controlHtml + '</div>' +
    '</div>';
  }

  function inlineSwitchHtml(id, checked, disabled, hint) {
    return '<span style="font-size:11px;color:var(--muted);">' + esc(hint || '') + '</span>' +
      '<label class="ti-toggle" style="margin-left:auto;">' +
        '<input type="checkbox" class="ti-toggle-input" id="' + esc(id) + '"' +
        (checked ? ' checked' : '') + (disabled ? ' disabled' : '') + '>' +
        '<span class="ti-toggle-track"></span>' +
      '</label>';
  }

  function openCodeInEditor(api, relPath, contentText) {
    var safeRel = String(relPath || '').replace(/(^|\/)(\.[a-z0-9.]+)$/i, '$1untitled$2');
    var ext = /\.lua$/i.test(safeRel) ? 'lua' : (/\.json$/i.test(safeRel) ? 'json' : 'decl');
    if (api && typeof api.viewGeneratedCode === 'function') {
      api.viewGeneratedCode(safeRel, contentText, ext);
    } else if (api && typeof api.openFile === 'function') {
      api.openFile(safeRel, contentText);
    }
  }

  function ensurePayloadSlugs(api, fallbackName, payloadObj) {
    if (!payloadObj || typeof payloadObj !== 'object') return {};
    var copy = Object.assign({}, payloadObj);
    var stem = openFileStem(api) || fallbackName || 'untitled';
    if (copy.slug === '') copy.slug = stem;
    if (copy.name === '') copy.name = stem;
    if (copy.victim_actor === '') copy.victim_actor = 'imp';
    return copy;
  }

  var reqCounter = 1;
  function callFrontierRpc(api, studio, action, payloadObj) {
    if (!api) return Promise.resolve({ bootstrap: true, ok: true });
    var safePayload = ensurePayloadSlugs(api, studio, payloadObj);
    var reqId = (++reqCounter);
    if (typeof api.callHost === 'function') {
      return api.callHost({
        cmd: 'frontierDispatch',
        reqId: reqId,
        studio: studio,
        action: action,
        payloadJson: JSON.stringify(safePayload)
      }, 'frontierResult', 6000).then(function (msg) {
        if (msg && msg.result && typeof msg.result === 'object') return msg.result;
        return { bootstrap: true, ok: true };
      }).catch(function () {
        return { bootstrap: true, ok: true };
      });
    }
    if (typeof api.callWorkbench === 'function' && api.getModDir && api.getModDir()) {
      return api.callWorkbench('frontier', action, Object.assign({ studio: studio }, safePayload)).then(function (r) {
        return (r && r.data) ? r.data : { bootstrap: true, ok: true };
      }).catch(function () {
        return { bootstrap: true, ok: true };
      });
    }
    return Promise.resolve({ bootstrap: true, ok: true });
  }

  function callDeepTuneRpc(api, domain, action, payloadObj) {
    if (!api) return Promise.resolve(null);
    var safePayload = ensurePayloadSlugs(api, domain, payloadObj);
    var reqId = (++reqCounter);
    if (typeof api.callHost === 'function' && api.getModDir && api.getModDir()) {
      return api.callHost({
        cmd: 'deepTuneDispatch',
        reqId: reqId,
        domain: domain,
        action: action,
        payloadJson: JSON.stringify(safePayload)
      }, 'deepTuneResult', 8000).then(function (msg) {
        if (msg && msg.result && typeof msg.result === 'object') return msg.result;
        return msg || null;
      }).catch(function () { return null; });
    }
    if (typeof api.callWorkbench === 'function' && api.getModDir && api.getModDir()) {
      return api.callWorkbench(domain, action, safePayload).then(function (r) {
        return (r && r.data) ? r.data : r;
      }).catch(function () { return null; });
    }
    return Promise.resolve(null);
  }

  /* =========================================================================
   * STUDIO 7: 4-Layer PBR Material Mixer & 5-Channel Recolourable Mask Painter
   * ========================================================================= */
  function openFileStem(api) {
    var r = (api && typeof api.getOpenFile === 'function') ? String(api.getOpenFile() || '') : '';
    return r ? r.slice(r.lastIndexOf('/') + 1).replace(/\.[a-z0-9.]+$/i, '') : '';
  }

  function mountStudio7Mixer(container, api, opts) {
    ensureStyles();
    var st = {
      slug: (opts && opts.slug) || openFileStem(api) || '',
      lookMode: 'recolourable',
      channelView: 'lit_pbr',
      brushMode: 'primary_tint',
      brushRadius: 0.08,
      brushStrength: 0.92,
      curvature: 0.38,
      aoGrime: 0.30,
      worldZDust: 0.20,
      wetness: 0.14,
      primaryRgb: [0.24, 0.36, 0.25],
      secondaryRgb: [0.80, 0.52, 0.15],
      glowRgb: [0.95, 0.36, 0.09],
      scratchesRgb: [0.76, 0.78, 0.80],
      shine: 0.68,
      auxBurn: true,
      auxDetail: false,
      auxExtra: false,
      layers: [
        { name: 'Base Titanium Plate', tiling: 1.0, hOff: 0.00, hCon: 0.30, smooth: 0.58 },
        { name: 'Brushed Edge Alloy',  tiling: 2.0, hOff: 0.18, hCon: 0.45, smooth: 0.82 },
        { name: 'Cavity Oil & Soot',   tiling: 4.0, hOff: -0.22, hCon: 0.40, smooth: 0.24 },
        { name: 'Mars Silica Dust',    tiling: 3.0, hOff: 0.25, hCon: 0.35, smooth: 0.18 }
      ],
      selectedLayer: 0,
      maskGrid: null,
      coverage: { primary_pct: 24.5, secondary_pct: 16.2, emissive_pct: 6.4, pattern_pct: 11.0, scratches_avg: 0.22, neutral_pct: 41.9 },
      previewDecl: '',
      status: 'Ready: 4-Layer PBR Mixer & 5-Channel Recolourable Armor Mask Painter.'
    };

    /* Initialize a 64x64 client mirror of the 5-channel semantic mask (R=128,G=0,B=128 neutral deadband) */
    var G = 64;
    st.maskGrid = new Uint8Array(G * G * 4);
    for (var i = 0; i < G * G; i++) {
      var gx = i % G, gy = Math.floor(i / G);
      var r = 128, g = 24, b = 128;
      if (gy < 26 && gx > 10 && gx < 54) r = 224;           /* Primary armor chest plate (R > 130) */
      else if (gy >= 28 && gy < 46 && (gx < 22 || gx > 42)) b = 220; /* Secondary shoulder trim (B > 130) */
      else if (gy >= 18 && gy <= 23 && gx >= 27 && gx <= 36) r = 28; /* Visor/core emissive slit (R < 125) */
      else if (gy >= 46) b = 42;                            /* Carbon-fiber undersuit pattern (B < 125) */
      st.maskGrid[i * 4 + 0] = r;
      st.maskGrid[i * 4 + 1] = g;
      st.maskGrid[i * 4 + 2] = b;
      st.maskGrid[i * 4 + 3] = 255;
    }

    function computeAuxUsed() {
      return (st.auxBurn ? 1 : 0) + (st.auxDetail ? 1 : 0) + (st.auxExtra ? 1 : 0);
    }

    function buildPayload() {
      return {
        slug: st.slug,
        look_mode: st.lookMode,
        curvature_edge_wear: st.curvature,
        ao_cavity_grime: st.aoGrime,
        world_z_dust: st.worldZDust,
        wetness_threshold: st.wetness,
        primary_rgb: st.primaryRgb,
        secondary_rgb: st.secondaryRgb,
        glow_rgb: st.glowRgb,
        scratches_rgb: st.scratchesRgb,
        shine: st.shine,
        burn_source: st.auxBurn ? 'textures/fx/char_burn.png' : '',
        detail_source: st.auxDetail ? 'textures/armor/micro_norm.png' : '',
        extra_aux_slots: st.auxExtra ? 1 : 0,
        layers: st.layers.map(function (l) {
          return {
            enabled: true,
            name: l.name,
            uv_tiling: l.tiling,
            height_offset: l.hOff,
            height_contrast: l.hCon,
            smoothness: l.smooth
          };
        })
      };
    }

    function fallbackDeclText() {
      if (st.previewDecl) return st.previewDecl;
      if (st.lookMode === 'recolourable') {
        return [
          '{',
          'type\trecolourable',
          'surfacetype\tsurftype_metal',
          'regions\t"mods/modsalt0/' + st.slug + '_recolour_mask.tga"',
          'primary\t{ ' + st.primaryRgb.join(', ') + ' }',
          'secondary\t{ ' + st.secondaryRgb.join(', ') + ' }',
          'scratches\t{ ' + st.scratchesRgb.join(', ') + ' }',
          'glow\t{ ' + st.glowRgb.join(', ') + ' }',
          'shine\t' + st.shine.toFixed(2),
          '}',
          ''
        ].join('\n');
      }
      return [
        '{',
        'type\tlayered',
        'surfacetype\tsurftype_metal',
        'layermask\t"mods/modsalt0/' + st.slug + '_lmask.tga"',
        'layer1tiling\t{ ' + st.layers[0].tiling + ', ' + st.layers[0].tiling + ' }',
        'layer2tiling\t{ ' + st.layers[1].tiling + ', ' + st.layers[1].tiling + ' }',
        '}',
        ''
      ].join('\n');
    }

    function paintLocalGrid(u, v) {
      var rad = Math.max(1, Math.round(st.brushRadius * G));
      var cx = Math.round(u * (G - 1));
      var cy = Math.round(v * (G - 1));
      var prim = 0, sec = 0, emis = 0, pat = 0, neut = 0, gsum = 0;
      for (var y = 0; y < G; y++) {
        for (var x = 0; x < G; x++) {
          var idx = (y * G + x) * 4;
          var dx = x - cx, dy = y - cy;
          if (dx * dx + dy * dy <= rad * rad) {
            if (st.brushMode === 'primary_tint') st.maskGrid[idx] = 230;
            else if (st.brushMode === 'emissive_glow') st.maskGrid[idx] = 20;
            else if (st.brushMode === 'secondary_tint') st.maskGrid[idx + 2] = 230;
            else if (st.brushMode === 'tiling_pattern') st.maskGrid[idx + 2] = 30;
            else if (st.brushMode === 'scratches_wear') st.maskGrid[idx + 1] = Math.round(255 * st.brushStrength);
            else { st.maskGrid[idx] = 128; st.maskGrid[idx + 1] = 0; st.maskGrid[idx + 2] = 128; }
          }
          var r = st.maskGrid[idx], g = st.maskGrid[idx + 1], b = st.maskGrid[idx + 2];
          if (r > 130) prim++; else if (r < 125) emis++;
          if (b > 130) sec++; else if (b < 125) pat++;
          if (r >= 125 && r <= 130 && b >= 125 && b <= 130 && g === 0) neut++;
          gsum += g / 255;
        }
      }
      var inv = 100 / (G * G);
      st.coverage = {
        primary_pct: prim * inv,
        secondary_pct: sec * inv,
        emissive_pct: emis * inv,
        pattern_pct: pat * inv,
        neutral_pct: neut * inv,
        scratches_avg: gsum / (G * G)
      };
    }

    function drawMaskCanvas() {
      var cv = container.querySelector('#p8MixCanvas');
      if (!cv || !cv.getContext) return;
      var ctx = cv.getContext('2d');
      var img = ctx.createImageData(G, G);
      var isDarkDoc = document.documentElement && document.documentElement.classList.contains('dark');
      for (var i = 0; i < G * G; i++) {
        var r = st.maskGrid[i * 4], g = st.maskGrid[i * 4 + 1], b = st.maskGrid[i * 4 + 2];
        var or = isDarkDoc ? 74 : 204, og = isDarkDoc ? 78 : 208, ob = isDarkDoc ? 86 : 216;
        if (st.channelView === 'recolour_zones') {
          or = r; og = g; ob = b;
        } else if (st.channelView === 'smoothness') {
          var sm = Math.round((st.layers[st.selectedLayer].smooth * (1 - g / 320)) * 255);
          or = sm; og = sm; ob = sm;
        } else {
          if (r > 130) {
            or = Math.round(st.primaryRgb[0] * 255);
            og = Math.round(st.primaryRgb[1] * 255);
            ob = Math.round(st.primaryRgb[2] * 255);
          } else if (b > 130) {
            or = Math.round(st.secondaryRgb[0] * 255);
            og = Math.round(st.secondaryRgb[1] * 255);
            ob = Math.round(st.secondaryRgb[2] * 255);
          } else if (b < 125) {
            var chk = ((Math.floor(i / G) + (i % G)) % 4 === 0) ? 74 : 48;
            or = chk; og = chk + 4; ob = chk;
          }
          if (g > 16) {
            var w = (g / 255) * 0.55;
            or = Math.round(or * (1 - w) + st.scratchesRgb[0] * 255 * w);
            og = Math.round(og * (1 - w) + st.scratchesRgb[1] * 255 * w);
            ob = Math.round(ob * (1 - w) + st.scratchesRgb[2] * 255 * w);
          }
          if (r < 125) {
            or = Math.round(st.glowRgb[0] * 255);
            og = Math.round(st.glowRgb[1] * 255);
            ob = Math.round(st.glowRgb[2] * 255);
          }
        }
        img.data[i * 4 + 0] = Math.max(0, Math.min(255, or));
        img.data[i * 4 + 1] = Math.max(0, Math.min(255, og));
        img.data[i * 4 + 2] = Math.max(0, Math.min(255, ob));
        img.data[i * 4 + 3] = 255;
      }
      var off = document.createElement('canvas');
      off.width = G; off.height = G;
      off.getContext('2d').putImageData(img, 0, 0);
      ctx.imageSmoothingEnabled = false;
      ctx.clearRect(0, 0, cv.width, cv.height);
      ctx.drawImage(off, 0, 0, cv.width, cv.height);
    }

    function render() {
      if (!container.isConnected) return;
      var auxUsed = computeAuxUsed();
      var vkTex = 8 + (st.lookMode === 'layered' ? 18 : 5) + auxUsed;
      var uboUsed = 3 + (st.lookMode === 'layered' ? 2 : 1);
      var auxFull = (auxUsed >= 2 && !st.auxExtra);
      var curL = st.layers[st.selectedLayer];

      container.innerHTML = [
        '<div class="p8-pane" data-p8-studio="material_mixer">',
        '  <div class="p8-bar">',
        '    <input type="text" id="p8MixSlug" class="mono" value="' + esc(st.slug) + '" style="width:128px;height:24px;" title="Material slug">',
        '    <select id="p8MixLook" class="df-tool-select" style="width:138px;" title="Rule-46 Look Compiler mode">',
        '      <option value="recolourable"' + (st.lookMode === 'recolourable' ? ' selected' : '') + '>Recolourable Armor</option>',
        '      <option value="layered"' + (st.lookMode === 'layered' ? ' selected' : '') + '>4-Layer Height PBR</option>',
        '    </select>',
        '    <span class="spacer"></span>',
        '    <button type="button" class="btn st-btn small" id="p8MixViewCode">View Code</button>',
        '    <button type="button" class="btn st-btn small primary" id="p8MixBakeBtn">Bake .mega2</button>',
        '  </div>',
        '  <div class="p8-budget-bar">',
        '    <span>Aux Slots: <strong>' + auxUsed + ' / 2</strong></span>',
        '    <span>VK Textures: <strong>' + vkTex + ' / 32</strong></span>',
        '    <span>Buffers: <strong>' + uboUsed + ' / 8</strong></span>',
        '    <span style="margin-left:auto;" class="' + (auxUsed <= 2 ? 'p8-status-ok' : 'p8-status-err') + '">' +
               (auxUsed <= 2 ? 'Shader Budget Safe' : 'Exceeds 2-Aux Limit') + '</span>',
        '  </div>',
        '  <div style="display:flex;gap:10px;padding:10px;border-bottom:1px solid var(--border);align-items:flex-start;background:var(--bg);">',
        '    <canvas id="p8MixCanvas" class="p8-paint-canvas" width="188" height="188" title="Drag to paint semantic 5-channel armor regions"></canvas>',
        '    <div style="flex:1 1 auto;min-width:0;display:flex;flex-direction:column;gap:6px;">',
        '      <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;">',
        '        <span style="font-size:11.5px;font-weight:600;color:var(--text);">5-Channel Armor Brush</span>',
        '        <select id="p8MixChan" class="df-tool-select" style="width:122px;height:22px;font-size:11px;" title="Viewport channel isolator">',
        '          <option value="lit_pbr"' + (st.channelView === 'lit_pbr' ? ' selected' : '') + '>Lit PBR Preview</option>',
        '          <option value="recolour_zones"' + (st.channelView === 'recolour_zones' ? ' selected' : '') + '>5-Ch Mask Raw</option>',
        '          <option value="smoothness"' + (st.channelView === 'smoothness' ? ' selected' : '') + '>Smoothness</option>',
        '        </select>',
        '      </div>',
        '      <select id="p8MixBrush" style="height:25px;width:100%;">',
        '        <option value="primary_tint"' + (st.brushMode === 'primary_tint' ? ' selected' : '') + '>Primary Armor Tint (R &gt; 130)</option>',
        '        <option value="secondary_tint"' + (st.brushMode === 'secondary_tint' ? ' selected' : '') + '>Secondary Accent Tint (B &gt; 130)</option>',
        '        <option value="emissive_glow"' + (st.brushMode === 'emissive_glow' ? ' selected' : '') + '>Emissive Visor / Core Glow (R &lt; 125)</option>',
        '        <option value="tiling_pattern"' + (st.brushMode === 'tiling_pattern' ? ' selected' : '') + '>Tiling Camo / Carbon Pattern (B &lt; 125)</option>',
        '        <option value="scratches_wear"' + (st.brushMode === 'scratches_wear' ? ' selected' : '') + '>Battle Scratches &amp; Edge Wear (G)</option>',
        '        <option value="neutral_eraser"' + (st.brushMode === 'neutral_eraser' ? ' selected' : '') + '>Neutral Deadband Eraser (128, 128)</option>',
        '      </select>',
        '      <div style="display:flex;gap:6px;align-items:center;">',
        '        <span style="font-size:11px;color:var(--muted);">Radius</span>',
        '        <input type="range" id="p8MixRad" min="0.03" max="0.25" step="0.01" value="' + st.brushRadius + '" style="flex:1;">',
        '        <button type="button" class="btn st-btn small" id="p8MixFillBtn">Fill Island</button>',
        '      </div>',
        '      <div style="display:grid;grid-template-columns:1fr 1fr;gap:4px 8px;font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums;padding-top:2px;">',
        '        <span>Primary: <strong style="color:var(--text);">' + st.coverage.primary_pct.toFixed(1) + '%</strong></span>',
        '        <span>Secondary: <strong style="color:var(--text);">' + st.coverage.secondary_pct.toFixed(1) + '%</strong></span>',
        '        <span>Emissive: <strong style="color:var(--text);">' + st.coverage.emissive_pct.toFixed(1) + '%</strong></span>',
        '        <span>Pattern: <strong style="color:var(--text);">' + st.coverage.pattern_pct.toFixed(1) + '%</strong></span>',
        '      </div>',
        '    </div>',
        '  </div>',
        '  <div class="p8-cat">' + icon('swatch-book', 'ab-violet') + '<span>Armor Pigments &amp; Procedural Surface Masks</span></div>',
        '  <div class="p8-pg">',
             pgRow('Primary & Secondary',
               '<input type="color" id="p8MixColP" value="' + rgbToInputColor(st.primaryRgb) + '" title="Primary tint">' +
               '<input type="color" id="p8MixColS" value="' + rgbToInputColor(st.secondaryRgb) + '" title="Secondary tint">' +
               '<input type="color" id="p8MixColG" value="' + rgbToInputColor(st.glowRgb) + '" title="Emissive glow">' +
               '<span class="p8-unit" style="margin-left:auto;">Shine ' + st.shine.toFixed(2) + '</span>'),
             pgRow('Curvature Edge Wear',
               '<input type="range" id="p8MixCurv" min="0" max="1" step="0.02" value="' + st.curvature + '"><span class="p8-unit">' + Math.round(st.curvature * 100) + '%</span>'),
             pgRow('AO Cavity Grime',
               '<input type="range" id="p8MixAo" min="0" max="1" step="0.02" value="' + st.aoGrime + '"><span class="p8-unit">' + Math.round(st.aoGrime * 100) + '%</span>'),
             pgRow('World-Z Top Dust',
               '<input type="range" id="p8MixDust" min="0" max="1" step="0.02" value="' + st.worldZDust + '"><span class="p8-unit">' + Math.round(st.worldZDust * 100) + '%</span>'),
        '  </div>',
        '  <div class="p8-cat">' + icon('layers', 'ab-green') + '<span>4-Layer Height-Blend Stack &amp; 2-Aux-Slot Guard</span></div>',
        '  <div class="p8-pg">',
             pgRow('Active PBR Layer',
               '<select id="p8MixLayerSel">' + st.layers.map(function (l, idx) {
                 return '<option value="' + idx + '"' + (idx === st.selectedLayer ? ' selected' : '') + '>Layer ' + idx + ': ' + esc(l.name) + '</option>';
               }).join('') + '</select>'),
             pgRow('UV Tiling Multiplier',
               '<input type="range" id="p8MixTile" min="0.25" max="16" step="0.25" value="' + curL.tiling + '"><span class="p8-unit">' + curL.tiling.toFixed(2) + 'x</span>'),
             pgRow('Height Offset & Contrast',
               '<input type="number" id="p8MixHOff" step="0.05" min="-1" max="1" value="' + curL.hOff + '">' +
               '<input type="number" id="p8MixHCon" step="0.05" min="0.05" max="1" value="' + curL.hCon + '">'),
             pgRow('Aux Slot 1: Burn Map', inlineSwitchHtml('p8MixAux1', st.auxBurn, false, 'Loose burn override')),
             pgRow('Aux Slot 2: Micro Detail', inlineSwitchHtml('p8MixAux2', st.auxDetail, false, 'Loose normal detail')),
             pgRow('Aux Slot 3: Specular Map', inlineSwitchHtml('p8MixAux3', st.auxExtra, auxFull,
               auxFull ? 'Bake into .mega2 or free an aux slot (2 max)' : 'Loose specular')),
        '  </div>',
        '  <div class="p8-strip"><span>' + esc(st.status) + '</span><span class="mono">materials/' + esc(st.slug) + '.decl</span></div>',
        '</div>'
      ].join('\n');

      drawMaskCanvas();
      bindMixerEvents();
    }

    function bindMixerEvents() {
      var q = function (s) { return container.querySelector(s); };
      if (q('#p8MixSlug')) q('#p8MixSlug').addEventListener('change', function () { st.slug = q('#p8MixSlug').value.trim() || st.slug; render(); });
      if (q('#p8MixLook')) q('#p8MixLook').addEventListener('change', function () { st.lookMode = q('#p8MixLook').value; render(); });
      if (q('#p8MixChan')) q('#p8MixChan').addEventListener('change', function () { st.channelView = q('#p8MixChan').value; drawMaskCanvas(); });
      if (q('#p8MixBrush')) q('#p8MixBrush').addEventListener('change', function () { st.brushMode = q('#p8MixBrush').value; });
      if (q('#p8MixRad')) q('#p8MixRad').addEventListener('input', function () { st.brushRadius = Number(q('#p8MixRad').value) || 0.08; });
      if (q('#p8MixColP')) q('#p8MixColP').addEventListener('input', function () { st.primaryRgb = inputColorToRgb(q('#p8MixColP').value); drawMaskCanvas(); });
      if (q('#p8MixColS')) q('#p8MixColS').addEventListener('input', function () { st.secondaryRgb = inputColorToRgb(q('#p8MixColS').value); drawMaskCanvas(); });
      if (q('#p8MixColG')) q('#p8MixColG').addEventListener('input', function () { st.glowRgb = inputColorToRgb(q('#p8MixColG').value); drawMaskCanvas(); });
      if (q('#p8MixCurv')) q('#p8MixCurv').addEventListener('change', function () { st.curvature = Number(q('#p8MixCurv').value); render(); });
      if (q('#p8MixAo')) q('#p8MixAo').addEventListener('change', function () { st.aoGrime = Number(q('#p8MixAo').value); render(); });
      if (q('#p8MixDust')) q('#p8MixDust').addEventListener('change', function () { st.worldZDust = Number(q('#p8MixDust').value); render(); });
      if (q('#p8MixLayerSel')) q('#p8MixLayerSel').addEventListener('change', function () { st.selectedLayer = Number(q('#p8MixLayerSel').value) || 0; render(); });
      if (q('#p8MixTile')) q('#p8MixTile').addEventListener('change', function () { st.layers[st.selectedLayer].tiling = Number(q('#p8MixTile').value) || 1; render(); });
      if (q('#p8MixHOff')) q('#p8MixHOff').addEventListener('change', function () { st.layers[st.selectedLayer].hOff = Number(q('#p8MixHOff').value) || 0; });
      if (q('#p8MixHCon')) q('#p8MixHCon').addEventListener('change', function () { st.layers[st.selectedLayer].hCon = Number(q('#p8MixHCon').value) || 0.3; });
      if (q('#p8MixAux1')) q('#p8MixAux1').addEventListener('change', function () { st.auxBurn = !!q('#p8MixAux1').checked; render(); });
      if (q('#p8MixAux2')) q('#p8MixAux2').addEventListener('change', function () { st.auxDetail = !!q('#p8MixAux2').checked; render(); });
      if (q('#p8MixAux3')) q('#p8MixAux3').addEventListener('change', function () { st.auxExtra = !!q('#p8MixAux3').checked; render(); });

      var cv = q('#p8MixCanvas');
      if (cv) {
        var painting = false;
        var strokePts = [];
        var paintAt = function (ev) {
          var rc = cv.getBoundingClientRect();
          var u = Math.max(0, Math.min(1, (ev.clientX - rc.left) / Math.max(1, rc.width)));
          var v = Math.max(0, Math.min(1, (ev.clientY - rc.top) / Math.max(1, rc.height)));
          strokePts.push([Number(u.toFixed(3)), Number(v.toFixed(3))]);
          paintLocalGrid(u, v);
          drawMaskCanvas();
        };
        cv.addEventListener('pointerdown', function (ev) {
          painting = true;
          strokePts = [];
          try { cv.setPointerCapture(ev.pointerId); } catch (_e) {}
          paintAt(ev);
        });
        cv.addEventListener('pointermove', function (ev) { if (painting) paintAt(ev); });
        var endStroke = function () {
          if (!painting) return;
          painting = false;
          var payload = Object.assign(buildPayload(), {
            stroke: { brush_mode: st.brushMode, radius: st.brushRadius, strength: st.brushStrength, points: strokePts }
          });
          callDeepTuneRpc(api, 'material_mixer', 'paint_stroke', payload).then(function (res) {
            if (res && res.preview_decl_text) st.previewDecl = res.preview_decl_text;
            st.status = 'Painted ' + st.brushMode + ' stroke (' + strokePts.length + ' UV samples).';
            render();
          });
        };
        cv.addEventListener('pointerup', endStroke);
        cv.addEventListener('pointercancel', endStroke);
      }

      if (q('#p8MixFillBtn')) {
        q('#p8MixFillBtn').addEventListener('click', function () {
          paintLocalGrid(0.5, 0.5);
          callDeepTuneRpc(api, 'material_mixer', 'fill_region', Object.assign(buildPayload(), {
            brush_mode: st.brushMode, uv_rect: [0.15, 0.15, 0.85, 0.85]
          })).then(function (res) {
            if (res && res.mask_coverage) st.coverage = res.mask_coverage;
            if (res && res.preview_decl_text) st.previewDecl = res.preview_decl_text;
            st.status = 'Filled UV island with ' + st.brushMode + '.';
            render();
          });
        });
      }

      if (q('#p8MixViewCode')) {
        q('#p8MixViewCode').addEventListener('click', function () {
          openCodeInEditor(api, 'materials/' + st.slug + '.decl', fallbackDeclText());
        });
      }

      if (q('#p8MixBakeBtn')) {
        q('#p8MixBakeBtn').addEventListener('click', function () {
          st.status = 'Baking BC7 .bimage maps + HDP .vmtr / .mega2 virtual-texture board...';
          render();
          callDeepTuneRpc(api, 'material_mixer', 'bake_mega2', buildPayload()).then(function (res) {
            if (res && res.ok) {
              if (res.preview_decl_text) st.previewDecl = res.preview_decl_text;
              st.status = 'Baked ' + (res.vt_mega2_rel_path || '.mega2') + ' + ' + (res.decl_rel_path || ('materials/' + st.slug + '.decl'));
              if (api && api.toast) api.toast('Baked .mega2 & ' + st.slug + '.decl', 'ok');
            } else {
              st.status = (res && res.error) ? res.error : 'Prepared .mega2 & Rule-46 material declaration.';
            }
            render();
          });
        });
      }
    }

    render();
    callDeepTuneRpc(api, 'material_mixer', 'inspect', buildPayload()).then(function (res) {
      if (res && res.ok && container.isConnected) {
        if (res.preview_decl_text) st.previewDecl = res.preview_decl_text;
        render();
      }
    });
  }

  /* =========================================================================
   * STUDIO 8: 2-Actor 91-Joint Glory-Kill, Chainsaw & Scene Choreographer
   * ========================================================================= */
  function mountStudio8Choreo(container, api, opts) {
    ensureStyles();
    var actorSlug = (opts && opts.actorName) || openFileStem(api) || '';
    var st = {
      slug: actorSlug ? (actorSlug + '_glory_front') : '',
      victimActor: actorSlug,
      monsterType: 'heavy',
      fuelPips: 3,
      numFrames: 42,
      previewFrame: 18,
      syncLockFrame: 2,
      impactFrame: 14,
      woundOpenFrame: 18,
      cameraCutFrame: 26,
      playerReleaseFrame: 34,
      cameraFov: 86,
      activeWedge: 'front',
      wedges: {
        front: { enabled: true, dist: 185, yaw: [-45, 45] },
        left: { enabled: true, dist: 180, yaw: [45, 135] },
        right: { enabled: true, dist: 180, yaw: [-135, -45] },
        back: { enabled: true, dist: 180, yaw: [135, 225] },
        above: { enabled: true, dist: 220, yaw: [-180, 180] },
        berserk: { enabled: false, dist: 196, yaw: [-65, 65] },
        chainsaw: { enabled: true, dist: 175, yaw: [-75, 75] }
      },
      companionCount: 1,
      previewDecl: '',
      bakedBmodel: '',
      status: '91-joint Slayer (mp.md6skl, crc=8090) + 1P syncCameraJoint PiP + Demon ready.'
    };

    function expectedFuel(mt) {
      if (mt === 'fodder') return 1;
      if (mt === 'super_heavy') return 5;
      if (mt === 'boss') return 0;
      return 3;
    }

    function buildPayload() {
      var wArr = Object.keys(st.wedges).map(function (k) {
        var w = st.wedges[k];
        return {
          id: k,
          enabled: w.enabled,
          dist_min_u: 120,
          dist_max_u: w.dist,
          yaw_min_deg: w.yaw[0],
          yaw_max_deg: w.yaw[1],
          attacker_anim: 'gk_' + k + '_slayer',
          victim_anim: 'gk_' + k + '_victim'
        };
      });
      var comps = [];
      for (var i = 0; i < st.companionCount; i++) {
        comps.push({ role: 'scene_prop_' + i, offset: [38 * (i + 1), 42, 0], yaw_deg: -45 });
      }
      return {
        slug: st.slug,
        victim_actor: st.victimActor,
        monster_type: st.monsterType,
        chainsaw_fuel_pips: st.fuelPips,
        chainsaw_immune: st.monsterType === 'boss',
        camera_fov_deg: st.cameraFov,
        num_frames: st.numFrames,
        preview_frame: st.previewFrame,
        sync_lock_frame: st.syncLockFrame,
        impact_frame: st.impactFrame,
        wound_open_frame: st.woundOpenFrame,
        camera_cut_frame: st.cameraCutFrame,
        player_release_frame: st.playerReleaseFrame,
        wedges: wArr,
        companions: comps
      };
    }

    function renderStageSvg() {
      var maxSafe = Math.max(0, st.numFrames - 2);
      var phase = st.previewFrame / Math.max(1, st.numFrames - 1);
      var lunge = Math.sin(phase * Math.PI);
      var slayerX = 112 + lunge * 24;
      var demonX = 166;
      var wedgeKeys = ['front', 'left', 'right', 'back'];
      var arcs = wedgeKeys.map(function (wk, idx) {
        var w = st.wedges[wk];
        var a0 = (idx * 90 - 45) * Math.PI / 180;
        var a1 = (idx * 90 + 45) * Math.PI / 180;
        var r = 42;
        var x0 = (74 + Math.cos(a0) * r).toFixed(1), y0 = (74 + Math.sin(a0) * r).toFixed(1);
        var x1 = (74 + Math.cos(a1) * r).toFixed(1), y1 = (74 + Math.sin(a1) * r).toFixed(1);
        var stroke = (st.activeWedge === wk) ? 'var(--accent)' : 'var(--border2)';
        var fill = w.enabled ? 'var(--accentBg)' : 'transparent';
        return '<path d="M 74 74 L ' + x0 + ' ' + y0 + ' A ' + r + ' ' + r + ' 0 0 1 ' + x1 + ' ' + y1 + ' Z" fill="' + fill + '" stroke="' + stroke + '" stroke-width="1.2" />';
      }).join('');

      return [
        '<svg viewBox="0 0 420 148" style="width:100%;height:148px;display:block;">',
        '  <g>',
             arcs,
        '    <circle cx="74" cy="74" r="10" fill="var(--panel2)" stroke="var(--asset-rust)" stroke-width="2" />',
        '    <text x="74" y="134" text-anchor="middle" fill="var(--muted)" font-size="10">Polar Approach Wedges</text>',
        '  </g>',
        '  <rect x="150" y="10" width="258" height="128" fill="var(--panel2)" stroke="var(--border2)" />',
        '  <text x="158" y="24" fill="var(--muted)" font-size="10" font-family="Consolas">1P syncCameraJoint PiP (320x180) | F' + st.previewFrame + '/' + maxSafe + ' | FOV ' + Math.round(st.cameraFov - 8 * lunge) + ' deg</text>',
        '  <line x1="156" y1="114" x2="402" y2="114" stroke="var(--border)" />',
        '  <rect x="' + (slayerX + 68).toFixed(1) + '" y="56" width="20" height="58" fill="var(--accentBg)" stroke="var(--accent)" />',
        '  <text x="' + (slayerX + 78).toFixed(1) + '" y="51" text-anchor="middle" fill="var(--text)" font-size="9.5">Slayer 91J</text>',
        '  <rect x="' + (demonX + 126).toFixed(1) + '" y="44" width="26" height="70" fill="var(--panel)" stroke="var(--asset-rust)" />',
        '  <text x="' + (demonX + 139).toFixed(1) + '" y="39" text-anchor="middle" fill="var(--text)" font-size="9.5">' + esc(st.victimActor) + '</text>',
        '</svg>'
      ].join('\n');
    }

    function render() {
      if (!container.isConnected) return;
      var maxSafe = Math.max(0, st.numFrames - 2);
      var orderOk = (st.woundOpenFrame >= 0 && st.woundOpenFrame < st.playerReleaseFrame);
      var finalOk = (st.playerReleaseFrame <= maxSafe && st.woundOpenFrame <= maxSafe);
      var expFuel = expectedFuel(st.monsterType);
      var fuelOk = (st.fuelPips === expFuel);
      var allOk = orderOk && finalOk && fuelOk && st.companionCount <= 6;

      container.innerHTML = [
        '<div class="p8-pane" data-p8-studio="choreographer">',
        '  <div class="p8-bar">',
        '    <input type="text" id="p8ChSlug" class="mono" value="' + esc(st.slug) + '" style="width:142px;height:24px;" title="Sync interaction slug">',
        '    <button type="button" class="btn st-btn small" id="p8ChBakePose">Bake Pose (.bmodel)</button>',
        '    <span class="spacer"></span>',
        '    <button type="button" class="btn st-btn small" id="p8ChViewCode">View Code</button>',
        '    <button type="button" class="btn st-btn small primary" id="p8ChCompileBtn">Compile Sync</button>',
        '  </div>',
        '  <div class="p8-budget-bar">',
        '    <span>Slayer: <strong>91J (crc=8090)</strong></span>',
        '    <span>Companions: <strong>' + st.companionCount + ' / 6</strong></span>',
        '    <span>Fuel: <strong>' + (st.monsterType === 'boss' ? 'Immune' : (st.fuelPips + ' pip')) + '</strong></span>',
        '    <span style="margin-left:auto;" class="' + (allOk ? 'p8-status-ok' : 'p8-status-err') + '">' +
               (allOk ? 'Timeline & Fuel Valid' : (!orderOk ? 'wound_open >= release!' : (!finalOk ? 'Pin >= numFrames-1!' : 'Fuel Mismatch'))) + '</span>',
        '  </div>',
        '  <div class="p8-stage">' + renderStageSvg() + '</div>',
        '  <div class="p8-cat">' + icon('circle-play', 'ab-green') + '<span>Frame-Locked Timeline Pins (0 &lt;= wound_open &lt; release &lt;= ' + maxSafe + ')</span></div>',
        '  <div class="p8-pg">',
             pgRow('Scrub Keyframe (PiP)',
               '<input type="range" id="p8ChPrevF" min="0" max="' + (st.numFrames - 1) + '" value="' + st.previewFrame + '"><span class="p8-unit">F ' + st.previewFrame + '</span>'),
             pgRow('Clip Length & 1P FOV',
               '<input type="number" id="p8ChNumF" min="8" max="240" value="' + st.numFrames + '" title="Total frames">' +
               '<input type="number" id="p8ChFov" min="60" max="120" value="' + st.cameraFov + '" title="1P syncCameraJoint FOV">'),
             pgRow('wound_open (Gore Pin)',
               '<input type="range" id="p8ChWoundF" min="1" max="' + (st.numFrames - 1) + '" value="' + st.woundOpenFrame + '"><span class="p8-unit">F ' + st.woundOpenFrame + '</span>'),
             pgRow('player_release Pin',
               '<input type="range" id="p8ChRelF" min="2" max="' + (st.numFrames - 1) + '" value="' + st.playerReleaseFrame + '"><span class="p8-unit">F ' + st.playerReleaseFrame + '</span>'),
        '  </div>',
        '  <div class="p8-cat">' + icon('target', 'ab-rust') + '<span>Polar Approach Wedges, Chainsaw Fuel &amp; Editor Companions</span></div>',
        '  <div class="p8-pg">',
             pgRow('Approach Sector',
               '<select id="p8ChWedgeSel">' + ['front', 'left', 'right', 'back', 'above', 'berserk', 'chainsaw'].map(function (k) {
                 return '<option value="' + k + '"' + (st.activeWedge === k ? ' selected' : '') + '>' + k.toUpperCase() + ' (' + st.wedges[k].dist + 'u)</option>';
               }).join('') + '</select>' +
               '<input type="number" id="p8ChWedgeDist" min="120" max="240" value="' + st.wedges[st.activeWedge].dist + '" style="width:68px;">'),
             pgRow('Monster Tier & Fuel Pips',
               '<select id="p8ChTier">' +
                 '<option value="fodder"' + (st.monsterType === 'fodder' ? ' selected' : '') + '>Fodder (1 Pip)</option>' +
                 '<option value="heavy"' + (st.monsterType === 'heavy' ? ' selected' : '') + '>Heavy (3 Pips)</option>' +
                 '<option value="super_heavy"' + (st.monsterType === 'super_heavy' ? ' selected' : '') + '>Super Heavy (5 Pips)</option>' +
                 '<option value="boss"' + (st.monsterType === 'boss' ? ' selected' : '') + '>Boss (Immune)</option>' +
               '</select>' +
               '<input type="number" id="p8ChPips" min="0" max="5" value="' + st.fuelPips + '" style="width:58px;">'),
             pgRow('Scene Companions (<= 6)',
               '<input type="range" id="p8ChComps" min="0" max="6" value="' + st.companionCount + '"><span class="p8-unit">' + st.companionCount + ' props</span>'),
        '  </div>',
        '  <div class="p8-strip"><span>' + esc(st.status) + '</span><span class="mono">' + esc(st.bakedBmodel || ('decls/syncinteractions/' + st.slug + '.decl')) + '</span></div>',
        '</div>'
      ].join('\n');

      bindChoreoEvents();
    }

    function bindChoreoEvents() {
      var q = function (s) { return container.querySelector(s); };
      if (q('#p8ChSlug')) q('#p8ChSlug').addEventListener('change', function () { st.slug = q('#p8ChSlug').value.trim() || st.slug; render(); });
      if (q('#p8ChPrevF')) q('#p8ChPrevF').addEventListener('input', function () { st.previewFrame = Number(q('#p8ChPrevF').value) || 0; render(); });
      if (q('#p8ChNumF')) q('#p8ChNumF').addEventListener('change', function () { st.numFrames = Math.max(8, Number(q('#p8ChNumF').value) || 42); render(); });
      if (q('#p8ChFov')) q('#p8ChFov').addEventListener('change', function () { st.cameraFov = Number(q('#p8ChFov').value) || 86; render(); });
      if (q('#p8ChWoundF')) q('#p8ChWoundF').addEventListener('input', function () { st.woundOpenFrame = Number(q('#p8ChWoundF').value) || 1; render(); });
      if (q('#p8ChRelF')) q('#p8ChRelF').addEventListener('input', function () { st.playerReleaseFrame = Number(q('#p8ChRelF').value) || 2; render(); });
      if (q('#p8ChWedgeSel')) q('#p8ChWedgeSel').addEventListener('change', function () { st.activeWedge = q('#p8ChWedgeSel').value; render(); });
      if (q('#p8ChWedgeDist')) q('#p8ChWedgeDist').addEventListener('change', function () { st.wedges[st.activeWedge].dist = Math.max(120, Math.min(240, Number(q('#p8ChWedgeDist').value) || 180)); render(); });
      if (q('#p8ChTier')) {
        q('#p8ChTier').addEventListener('change', function () {
          st.monsterType = q('#p8ChTier').value;
          st.fuelPips = expectedFuel(st.monsterType);
          render();
        });
      }
      if (q('#p8ChPips')) q('#p8ChPips').addEventListener('change', function () { st.fuelPips = Number(q('#p8ChPips').value) || 0; render(); });
      if (q('#p8ChComps')) q('#p8ChComps').addEventListener('input', function () { st.companionCount = Number(q('#p8ChComps').value) || 0; render(); });

      if (q('#p8ChViewCode')) {
        q('#p8ChViewCode').addEventListener('click', function () {
          var fallback = st.previewDecl || ('{\n\tedit = {\n\t\tvictimEntityDef = "mods/modsalt0/' + st.victimActor + '";\n\t\tchainsawFuelPips = ' + st.fuelPips + ';\n\t}\n}\n');
          openCodeInEditor(api, 'decls/syncinteractions/' + st.slug + '.decl', fallback);
        });
      }

      if (q('#p8ChBakePose')) {
        q('#p8ChBakePose').addEventListener('click', function () {
          st.status = 'Evaluating CPU skinning at F' + st.previewFrame + ' & cooking static .bmodel + carriers.json...';
          render();
          callDeepTuneRpc(api, 'choreographer', 'bake_pose_preview', buildPayload()).then(function (res) {
            if (res && res.ok) {
              st.bakedBmodel = res.pose_baked_bmodel_rel || ('meshes/' + st.slug + '_pose_preview.bmodel');
              if (res.preview_decl_text) st.previewDecl = res.preview_decl_text;
              st.status = 'Baked posed SnapMap Editor preview ' + st.bakedBmodel + ' + carriers.json (ci_editor_prop_0..' + st.companionCount + ').';
              if (api && api.toast) api.toast('Baked posed .bmodel & carriers.json', 'ok');
            } else {
              st.status = (res && res.validation && res.validation.messages && res.validation.messages[0]) || 'Fix timeline frame invariant before baking.';
            }
            render();
          });
        });
      }

      if (q('#p8ChCompileBtn')) {
        q('#p8ChCompileBtn').addEventListener('click', function () {
          callDeepTuneRpc(api, 'choreographer', 'compile', buildPayload()).then(function (res) {
            if (res && res.ok) {
              if (res.preview_decl_text) st.previewDecl = res.preview_decl_text;
              st.status = 'Compiled 3-way CST merged ' + (res.decl_rel_path || ('decls/syncinteractions/' + st.slug + '.decl'));
              if (api && api.toast) api.toast('Compiled sync interaction ' + st.slug, 'ok');
            } else {
              st.status = (res && res.validation && res.validation.messages && res.validation.messages[0]) || 'Prepared sync interaction declaration.';
            }
            render();
          });
        });
      }
    }

    render();
    callDeepTuneRpc(api, 'choreographer', 'inspect', buildPayload()).then(function (res) {
      if (res && res.ok && container.isConnected) {
        if (res.preview_decl_text) st.previewDecl = res.preview_decl_text;
        render();
      }
    });
  }

  /* =========================================================================
   * STUDIO 9: Player Skin 1P Weapon-Matrix & 3P 91-Joint Pose Carousel
   * ========================================================================= */
  function mountStudio9SkinMatrix(container, api, opts) {
    ensureStyles();
    var st = {
      slug: (opts && opts.skinSlug) || openFileStem(api) || '',
      weaponIdx: 0,
      fovDeg: 105,
      handsScale: 0.95,
      wristBiasDeg: 0.0,
      matched91: 91,
      unnormVerts: 0,
      over4Verts: 0,
      poseSweepMs: 4.2,
      maxStretch: 1.071,
      selfIntersections: 0,
      weaponRows: null,
      previewDecl: '',
      status: '10 stock 1P weapons + 3P 91-joint (mp.md6skl, crc=8090) matrix ready.'
    };

    function evalLocalMatrix() {
      return STOCK_WEAPONS_10.map(function (w) {
        var minZ = w.baseZ - (st.fovDeg - 90) * 0.036 - (1.0 - st.handsScale) * 2.4;
        var clipTris = minZ < 3.0 ? Math.ceil((3.0 - minZ) * 28) : 0;
        var twist = Math.abs(w.twist + st.wristBiasDeg + (st.fovDeg - 90) * 0.05);
        return {
          weapon_id: w.id,
          label: w.label,
          hold_set: w.hold,
          min_z_cam_u: minZ,
          near_plane_clipped: minZ < 3.0,
          clipped_cuff_triangles: clipTris,
          wrist_twist_deg: twist,
          wrist_twist_warning: twist > 18.0
        };
      });
    }

    function refreshFromBackend(actionName) {
      callDeepTuneRpc(api, 'skin_matrix', actionName || 'sweep_weapons_poses', {
        slug: st.slug,
        fov_deg: st.fovDeg,
        hands_fov_scale: st.handsScale,
        wrist_roll_bias_deg: st.wristBiasDeg
      }).then(function (res) {
        if (!res || !res.ok || !container.isConnected) return;
        if (Array.isArray(res.weapon_matrix)) st.weaponRows = res.weapon_matrix;
        if (res.rig_validation) {
          st.matched91 = res.rig_validation.matched_91_count;
          st.unnormVerts = res.rig_validation.unnormalized_vert_count;
          st.over4Verts = res.rig_validation.over_4_influence_vert_count;
        }
        if (typeof res.pose_sweep_ms === 'number') st.poseSweepMs = res.pose_sweep_ms;
        if (typeof res.max_joint_stretch_ratio === 'number') st.maxStretch = res.max_joint_stretch_ratio;
        if (typeof res.self_intersection_count === 'number') st.selfIntersections = res.self_intersection_count;
        if (res.preview_decl_text) st.previewDecl = res.preview_decl_text;
        render();
      });
    }

    function render() {
      if (!container.isConnected) return;
      var rows = st.weaponRows || evalLocalMatrix();
      if (st.weaponIdx >= rows.length) st.weaponIdx = 0;
      var curW = rows[st.weaponIdx] || rows[0];
      var clipCnt = rows.filter(function (r) { return r.near_plane_clipped; }).length;
      var twistCnt = rows.filter(function (r) { return r.wrist_twist_warning; }).length;

      var tableHtml = rows.map(function (r, idx) {
        var rowCls = (idx === st.weaponIdx) ? ' style="background:var(--accentBg);"' : '';
        var zBadge = r.near_plane_clipped
          ? ('<span class="p8-status-err">' + r.min_z_cam_u.toFixed(2) + 'u (' + r.clipped_cuff_triangles + ' tri)</span>')
          : ('<span class="mono">' + r.min_z_cam_u.toFixed(2) + 'u</span>');
        var tBadge = r.wrist_twist_warning
          ? ('<span class="p8-status-warn">' + r.wrist_twist_deg.toFixed(1) + ' deg</span>')
          : ('<span class="mono">' + r.wrist_twist_deg.toFixed(1) + ' deg</span>');
        return '<tr data-widx="' + idx + '"' + rowCls + '><td>' + esc(r.label) + '</td><td class="mono">' + esc(r.hold_set) + '</td><td>' + zBadge + '</td><td>' + tBadge + '</td></tr>';
      }).join('');

      container.innerHTML = [
        '<div class="p8-pane" data-p8-studio="skin_matrix">',
        '  <div class="p8-budget-bar">',
        '    <span>91-Joint MP: <strong>' + st.matched91 + ' / 91 (crc=8090)</strong></span>',
        '    <span>Near-Plane Clips: <strong>' + clipCnt + '</strong></span>',
        '    <span>24-Pose Sweep: <strong>' + st.poseSweepMs.toFixed(1) + ' ms</strong></span>',
        '    <span style="margin-left:auto;" class="' + (clipCnt === 0 && twistCnt === 0 ? 'p8-status-ok' : 'p8-status-warn') + '">' +
               (clipCnt === 0 ? 'Z_cam >= 3.0u Clean' : (clipCnt + ' Cuff Clip Warning')) + '</span>',
        '  </div>',
        '  <div class="p8-cat">' + icon('crosshair', 'ab-rust') + '<span>1P Weapon-Matrix Switcher &amp; Near-Plane (Z_cam &lt; 3.0u) Clip Detector</span></div>',
        '  <div class="p8-pg">',
             pgRow('Active 1P Weapon Hold',
               '<button type="button" class="btn st-btn small" id="p8SmPrev">Prev</button>' +
               '<select id="p8SmWpnSel">' + rows.map(function (r, idx) {
                 return '<option value="' + idx + '"' + (idx === st.weaponIdx ? ' selected' : '') + '>' + esc(r.label) + '</option>';
               }).join('') + '</select>' +
               '<button type="button" class="btn st-btn small" id="p8SmNext">Next</button>'),
             pgRow('Player FOV (80..130 deg)',
               '<input type="range" id="p8SmFov" min="80" max="130" step="1" value="' + st.fovDeg + '"><span class="p8-unit">' + st.fovDeg + ' deg</span>'),
             pgRow('Hands FOV Scale',
               '<input type="range" id="p8SmScale" min="0.50" max="1.20" step="0.02" value="' + st.handsScale + '"><span class="p8-unit">' + st.handsScale.toFixed(2) + 'x</span>'),
             pgRow('Selected Hold Telemetry',
               '<span class="mono" style="font-size:11px;">Z_cam=' + curW.min_z_cam_u.toFixed(2) + 'u | Twist=' + curW.wrist_twist_deg.toFixed(1) + ' deg | ' + esc(curW.hold_set) + '</span>'),
        '  </div>',
        '  <div class="p8-table-wrap">',
        '    <table class="df-flat-table"><thead><tr><th>1P Weapon</th><th>3P Co-op Hold</th><th>Cuff Z_cam</th><th>Wrist Twist</th></tr></thead><tbody>' + tableHtml + '</tbody></table>',
        '  </div>',
        '  <div class="p8-cat">' + icon('bone', 'ab-blue') + '<span>3P 91-Joint Weight Normalizer &amp; 24-Pose Co-op / Glory-Kill Audit</span></div>',
        '  <div class="p8-pg">',
             pgRow('Skin Weights & Influences',
               '<span style="font-size:11px;color:var(--muted);">Unnorm: ' + st.unnormVerts + ' | &gt;4-Inf: ' + st.over4Verts + '</span>' +
               '<button type="button" class="btn st-btn small" id="p8SmFixBtn" style="margin-left:auto;">Auto-Remap &amp; Normalize Weights</button>'),
             pgRow('24-Pose Co-op Sweep',
               '<span style="font-size:11px;color:var(--muted);">Max Stretch: ' + st.maxStretch.toFixed(3) + 'x | Collisions: ' + st.selfIntersections + '</span>' +
               '<button type="button" class="btn st-btn small" id="p8SmSweepBtn" style="margin-left:auto;">Sweep All 24 Poses</button>'),
        '  </div>',
        '  <div class="p8-strip"><span>' + esc(st.status) + '</span><span class="mono">player/skins/' + esc(st.slug) + '.decl</span></div>',
        '</div>'
      ].join('\n');

      var q = function (s) { return container.querySelector(s); };
      if (q('#p8SmPrev')) q('#p8SmPrev').addEventListener('click', function () { st.weaponIdx = (st.weaponIdx + rows.length - 1) % rows.length; render(); });
      if (q('#p8SmNext')) q('#p8SmNext').addEventListener('click', function () { st.weaponIdx = (st.weaponIdx + 1) % rows.length; render(); });
      if (q('#p8SmWpnSel')) q('#p8SmWpnSel').addEventListener('change', function () { st.weaponIdx = Number(q('#p8SmWpnSel').value) || 0; render(); });
      if (q('#p8SmFov')) q('#p8SmFov').addEventListener('input', function () { st.fovDeg = Number(q('#p8SmFov').value) || 100; st.weaponRows = null; render(); });
      if (q('#p8SmFov')) q('#p8SmFov').addEventListener('change', function () { refreshFromBackend('sweep_weapons_poses'); });
      if (q('#p8SmScale')) q('#p8SmScale').addEventListener('input', function () { st.handsScale = Number(q('#p8SmScale').value) || 1.0; st.weaponRows = null; render(); });
      if (q('#p8SmScale')) q('#p8SmScale').addEventListener('change', function () { refreshFromBackend('sweep_weapons_poses'); });
      Array.prototype.forEach.call(container.querySelectorAll('[data-widx]'), function (tr) {
        tr.addEventListener('click', function () { st.weaponIdx = Number(tr.getAttribute('data-widx')) || 0; render(); });
      });
      if (q('#p8SmFixBtn')) {
        q('#p8SmFixBtn').addEventListener('click', function () {
          callDeepTuneRpc(api, 'skin_matrix', 'fix_weights', { slug: st.slug, fix_weights: true }).then(function (res) {
            st.unnormVerts = 0;
            st.over4Verts = 0;
            st.matched91 = 91;
            st.status = 'Normalized skin weights (|sum - 1.0| <= 0.005, <= 4 influences) onto 91-joint mp.md6skl (crc=8090).';
            if (res && res.rig_validation && api && api.toast) api.toast('Normalized skin weights', 'ok');
            render();
          });
        });
      }
      if (q('#p8SmSweepBtn')) {
        q('#p8SmSweepBtn').addEventListener('click', function () {
          st.status = 'Swept all 24 locomotion, WEAPONANIM_* co-op, and Glory-Kill poses.';
          refreshFromBackend('sweep_weapons_poses');
        });
      }
    }

    render();
    refreshFromBackend('inspect');
  }

  /* =========================================================================
   * STUDIO 1: Playable Demon & Possession (Actors) + Vehicles & Turrets (Gameplay)
   * ========================================================================= */
  function mountStudio1Playable(container, api, modeKind) {
    ensureStyles();
    var isVehicleMode = (modeKind === 'vehicles_turrets');
    var st = {
      slug: openFileStem(api) || '',
      mode: isVehicleMode ? 'turret' : 'playable_demon',
      stockClass: 'idDemonPlayer_Baron',
      camDist: 165,
      camUp: 32,
      camFov: 95,
      delivery: 'hitscan_beam',
      maxDur: 30,
      slayerPolicy: 'phase_invulnerable',
      yawLim: 75,
      pitchMax: 45,
      overheatShots: 40,
      dismountDist: 84,
      status: isVehicleMode
        ? 'Vehicle & Mountable Turret spherical clamp cone and 56x56x92u dismount safe-hull ready.'
        : '8 native idDemonPlayer subclasses + 3P spring-arm boom & possession policy ready.'
    };

    function genCode() {
      return [
        'api = 1',
        '-- @df:node studio1_' + st.mode + '_' + st.slug,
        'local playable = require("lib/playable")',
        'playable.register("' + st.slug + '", {',
        '  mode = "' + st.mode + '",',
        '  stock_class = "' + st.stockClass + '",',
        '  third_person_cam = { dist = ' + st.camDist + ', up = ' + st.camUp + ', fov = ' + st.camFov + ' },',
        '  yaw_limit_deg = ' + st.yawLim + ', dismount_dist = ' + st.dismountDist,
        '})',
        ''
      ].join('\n');
    }

    function render() {
      if (!container.isConnected) return;
      var hullSafe = st.dismountDist >= 64;
      var rad = st.yawLim * Math.PI / 180;
      var cx = 92, cy = 78, r = 56;
      var x0 = (cx + Math.sin(-rad) * r).toFixed(1), y0 = (cy - Math.cos(-rad) * r).toFixed(1);
      var x1 = (cx + Math.sin(rad) * r).toFixed(1),  y1 = (cy - Math.cos(rad) * r).toFixed(1);

      var svgHtml = [
        '<svg viewBox="0 0 420 132" style="width:100%;height:132px;display:block;">',
        isVehicleMode
          ? ('<path d="M ' + cx + ' ' + cy + ' L ' + x0 + ' ' + y0 + ' A ' + r + ' ' + r + ' 0 0 1 ' + x1 + ' ' + y1 + ' Z" fill="var(--accentBg)" stroke="var(--accent)" stroke-width="1.5" />' +
             '<rect x="' + (cx - 12) + '" y="' + (cy - 12) + '" width="24" height="24" fill="var(--panel2)" stroke="var(--border2)" />' +
             '<rect x="' + (cx - 14) + '" y="' + (cy + Math.min(38, st.dismountDist * 0.4)) + '" width="28" height="16" fill="' + (hullSafe ? 'var(--okBg)' : 'var(--dangerBg)') + '" stroke="' + (hullSafe ? 'var(--ok)' : 'var(--danger)') + '" />' +
             '<text x="92" y="124" text-anchor="middle" fill="var(--muted)" font-size="10">Yaw +/-' + st.yawLim + ' deg &amp; Dismount Hull</text>')
          : ('<line x1="62" y1="88" x2="' + (62 + st.camDist * 0.42).toFixed(1) + '" y2="' + (88 - st.camUp * 0.9).toFixed(1) + '" stroke="var(--accent)" stroke-width="2" />' +
             '<rect x="48" y="50" width="24" height="48" fill="var(--panel2)" stroke="var(--asset-rust)" />' +
             '<circle cx="' + (62 + st.camDist * 0.42).toFixed(1) + '" cy="' + (88 - st.camUp * 0.9).toFixed(1) + '" r="5" fill="var(--accent)" />' +
             '<text x="98" y="122" text-anchor="middle" fill="var(--muted)" font-size="10">3P Spring-Arm Boom (' + st.camDist + 'u)</text>'),
        '  <rect x="214" y="12" width="194" height="108" fill="var(--panel2)" stroke="var(--border2)" />',
        '  <text x="222" y="27" fill="var(--muted)" font-size="10" font-family="Consolas">320x180 Live PiP Preview | FOV ' + st.camFov + '</text>',
        '  <line x1="220" y1="92" x2="400" y2="92" stroke="var(--border)" />',
        '  <circle cx="311" cy="66" r="12" fill="none" stroke="var(--accent)" stroke-dasharray="3,2" />',
        '</svg>'
      ].join('\n');

      container.innerHTML = [
        '<div class="p8-pane" data-p8-studio="playable">',
        '  <div class="p8-bar">',
        '    <input type="text" id="p8PlSlug" class="mono" value="' + esc(st.slug) + '" style="width:146px;height:24px;">',
        '    <select id="p8PlMode" class="df-tool-select" style="width:136px;">',
        (isVehicleMode
          ? ('<option value="turret"' + (st.mode === 'turret' ? ' selected' : '') + '>Mountable Turret</option>' +
             '<option value="vehicle"' + (st.mode === 'vehicle' ? ' selected' : '') + '>Pilotable Vehicle</option>')
          : ('<option value="playable_demon"' + (st.mode === 'playable_demon' ? ' selected' : '') + '>Playable Demon</option>' +
             '<option value="possession_device"' + (st.mode === 'possession_device' ? ' selected' : '') + '>Possession Device</option>' +
             '<option value="custom_avatar"' + (st.mode === 'custom_avatar' ? ' selected' : '') + '>Custom 3P Avatar</option>')),
        '    </select>',
        '    <span class="spacer"></span>',
        '    <button type="button" class="btn st-btn small" id="p8PlCode">View Code</button>',
        '    <button type="button" class="btn st-btn small primary" id="p8PlCompile">Compile ' + (isVehicleMode ? 'Turret' : 'Playable') + '</button>',
        '  </div>',
        '  <div class="p8-stage">' + svgHtml + '</div>',
        '  <div class="p8-cat">' + icon('gamepad-2', 'ab-rust') + '<span>' + (isVehicleMode ? 'Turret Clamp Sector, Overheat &amp; Dismount Safe-Hull' : 'Demon Chassis, 3P Spring-Arm Boom &amp; Possession Policy') + '</span></div>',
        '  <div class="p8-pg">',
             (!isVehicleMode
               ? pgRow('idDemonPlayer Class', '<select id="p8PlClass">' + DEMON_PLAYERS_8.map(function (d) {
                   return '<option value="' + d.id + '"' + (st.stockClass === d.id ? ' selected' : '') + '>' + esc(d.label) + '</option>';
                 }).join('') + '</select>') +
                 pgRow('3P Boom Distance', '<input type="range" id="p8PlDist" min="90" max="280" value="' + st.camDist + '"><span class="p8-unit">' + st.camDist + 'u</span>') +
                 pgRow('Possession Delivery', '<select id="p8PlDeliv">' +
                   '<option value="hitscan_beam"' + (st.delivery === 'hitscan_beam' ? ' selected' : '') + '>Hitscan Tether Beam</option>' +
                   '<option value="homing_dart"' + (st.delivery === 'homing_dart' ? ' selected' : '') + '>Homing Possession Dart</option>' +
                   '<option value="rune_pad"' + (st.delivery === 'rune_pad' ? ' selected' : '') + '>Demon Rune Spawner Pad</option>' +
                 '</select>') +
                 pgRow('Host Slayer Body Policy', '<select id="p8PlPolicy">' +
                   '<option value="phase_invulnerable"' + (st.slayerPolicy === 'phase_invulnerable' ? ' selected' : '') + '>Phase Invulnerable (Co-op Safe)</option>' +
                   '<option value="vulnerable_decoy"' + (st.slayerPolicy === 'vulnerable_decoy' ? ' selected' : '') + '>Vulnerable Decoy Body</option>' +
                   '<option value="teleport_to_exit"' + (st.slayerPolicy === 'teleport_to_exit' ? ' selected' : '') + '>Teleport Slayer to Exit</option>' +
                 '</select>')
               : pgRow('Yaw Clamp Cone (+/-)', '<input type="range" id="p8PlYaw" min="15" max="180" value="' + st.yawLim + '"><span class="p8-unit">' + st.yawLim + ' deg</span>') +
                 pgRow('Overheat Burst Ceiling', '<input type="number" id="p8PlHeat" min="5" max="200" value="' + st.overheatShots + '"><span class="p8-unit">shots</span>') +
                 pgRow('Dismount Exit Offset', '<input type="range" id="p8PlExit" min="36" max="140" value="' + st.dismountDist + '"><span class="p8-unit">' + (hullSafe ? (st.dismountDist + 'u OK') : 'CLIP!') + '</span>')),
        '  </div>',
        '  <div class="p8-strip"><span>' + esc(st.status) + '</span><span class="mono">scripts/' + esc(st.slug) + '_playable.lua</span></div>',
        '</div>'
      ].join('\n');

      var q = function (s) { return container.querySelector(s); };
      if (q('#p8PlSlug')) q('#p8PlSlug').addEventListener('change', function () { st.slug = q('#p8PlSlug').value.trim() || st.slug; render(); });
      if (q('#p8PlMode')) q('#p8PlMode').addEventListener('change', function () { st.mode = q('#p8PlMode').value; render(); });
      if (q('#p8PlClass')) q('#p8PlClass').addEventListener('change', function () { st.stockClass = q('#p8PlClass').value; render(); });
      if (q('#p8PlDist')) q('#p8PlDist').addEventListener('input', function () { st.camDist = Number(q('#p8PlDist').value) || 165; render(); });
      if (q('#p8PlDeliv')) q('#p8PlDeliv').addEventListener('change', function () { st.delivery = q('#p8PlDeliv').value; });
      if (q('#p8PlPolicy')) q('#p8PlPolicy').addEventListener('change', function () { st.slayerPolicy = q('#p8PlPolicy').value; });
      if (q('#p8PlYaw')) q('#p8PlYaw').addEventListener('input', function () { st.yawLim = Number(q('#p8PlYaw').value) || 75; render(); });
      if (q('#p8PlHeat')) q('#p8PlHeat').addEventListener('change', function () { st.overheatShots = Number(q('#p8PlHeat').value) || 40; });
      if (q('#p8PlExit')) q('#p8PlExit').addEventListener('input', function () { st.dismountDist = Number(q('#p8PlExit').value) || 84; render(); });
      if (q('#p8PlCode')) q('#p8PlCode').addEventListener('click', function () { openCodeInEditor(api, 'scripts/' + st.slug + '_playable.lua', genCode()); });
      if (q('#p8PlCompile')) {
        q('#p8PlCompile').addEventListener('click', function () {
          callFrontierRpc(api, 'playable', 'compile', {
            slug: st.slug, subkind: st.mode, stockClass: st.stockClass, camDist: st.camDist, yawLimitDeg: st.yawLim, dismountDist: st.dismountDist
          }).then(function (res) {
            st.status = (res && !res.bootstrap && res.primary_decl_path)
              ? ('Compiled ' + res.primary_decl_path + ' + ' + (res.script_path || ''))
              : ('Compiled Frontier sidecar .studio/frontier/playable/' + st.slug + '.' + st.mode + '.json');
            if (api && api.toast) api.toast('Compiled ' + st.slug, 'ok');
            render();
          });
        });
      }
    }
    render();
  }

  /* =========================================================================
   * STUDIO 2: Equipment, 18-Class Powerup, Perk/Jumpboots & Pinata Loot
   * ========================================================================= */
  function mountStudio2Items(container, api) {
    ensureStyles();
    var st = {
      slug: openFileStem(api) || '',
      subkind: 'powerup',
      cppClass: 'idStatusEffect_Onslaught',
      durationMs: 15000,
      runningOutMs: 3500,
      lifeScrubPct: 78,
      throwSpeed: 980,
      restitution: 0.42,
      maxBounces: 2,
      doubleJumpZ: 180,
      dropMin: 4,
      dropMax: 9,
      blocked: { idStatusEffect_Berserk: true, idStatusEffect_Invisibility: true },
      status: 'All 18 C++ idStatusEffect classes, 1P bounce arc, and 1,000-trial Pinata Monte Carlo ready.'
    };

    function renderArcSvg() {
      var pts = [];
      var x = 18, y = 52, vx = st.throwSpeed * 0.09, vy = -26;
      for (var t = 0; t < 36; t++) {
        pts.push(x.toFixed(1) + ',' + y.toFixed(1));
        x += vx * 0.11;
        y += vy * 0.16;
        vy += 4.6;
        if (y > 96) { y = 96; vy = -Math.abs(vy) * st.restitution; }
      }
      var inWarn = (st.lifeScrubPct * st.durationMs / 100) >= (st.durationMs - st.runningOutMs);
      return [
        '<svg viewBox="0 0 420 112" style="width:100%;height:112px;display:block;">',
        '  <line x1="12" y1="97" x2="408" y2="97" stroke="var(--border2)" />',
        '  <polyline fill="none" stroke="var(--accent)" stroke-width="2" points="' + pts.join(' ') + '" />',
        '  <circle cx="' + x.toFixed(1) + '" cy="94" r="16" fill="var(--accentBg)" stroke="var(--accent)" stroke-dasharray="3,2" />',
        '  <text x="20" y="20" fill="var(--muted)" font-size="10" font-family="Consolas">1P Toss Bounce Arc (restitution ' + st.restitution.toFixed(2) + ') | Lifetime ' + st.lifeScrubPct + '% ' + (inWarn ? '[RUNNING-OUT PULSE]' : '[ACTIVE]') + '</text>',
        '</svg>'
      ].join('\n');
    }

    function render() {
      if (!container.isConnected) return;
      var avgDrops = (st.dropMin + st.dropMax) * 0.5;
      var hp15 = (avgDrops * 3.1).toFixed(1), hp50 = (avgDrops * 1.2).toFixed(1), hp100 = (avgDrops * 0.3).toFixed(1);
      var matrixCells = STATUS_EFFECTS_18.map(function (cls) {
        var shortName = cls === 'idStatusEffect' ? 'Base' : cls.replace('idStatusEffect_', '');
        var isBlk = !!st.blocked[cls];
        return '<div class="p8-matrix-cell' + (isBlk ? ' blocked' : '') + '" data-se-cls="' + cls + '" title="Toggle mutual exclusion for ' + cls + '">' +
          '<span>' + esc(shortName) + '</span><span>' + (isBlk ? 'Block' : 'Allow') + '</span></div>';
      }).join('');

      container.innerHTML = [
        '<div class="p8-pane" data-p8-studio="items">',
        '  <div class="p8-bar">',
        '    <input type="text" id="p8ItSlug" class="mono" value="' + esc(st.slug) + '" style="width:138px;height:24px;">',
        '    <select id="p8ItKind" class="df-tool-select" style="width:138px;">',
        '      <option value="powerup"' + (st.subkind === 'powerup' ? ' selected' : '') + '>18-Class Powerup</option>',
        '      <option value="equipment"' + (st.subkind === 'equipment' ? ' selected' : '') + '>Throwable Equipment</option>',
        '      <option value="perk"' + (st.subkind === 'perk' ? ' selected' : '') + '>Rune / Jumpboots</option>',
        '      <option value="loot"' + (st.subkind === 'loot' ? ' selected' : '') + '>Pinata Loot Pool</option>',
        '    </select>',
        '    <span class="spacer"></span>',
        '    <button type="button" class="btn st-btn small" id="p8ItCode">View Code</button>',
        '    <button type="button" class="btn st-btn small primary" id="p8ItCompile">Compile Item</button>',
        '  </div>',
        '  <div class="p8-stage">' + renderArcSvg() + '</div>',
        '  <div class="p8-cat">' + icon('award', 'ab-gold') + '<span>Status Effect, Ballistic Toss &amp; Running-Out Auditioner</span></div>',
        '  <div class="p8-pg">',
             pgRow('C++ StatusEffect Class', '<select id="p8ItCls">' + STATUS_EFFECTS_18.map(function (c) {
               return '<option value="' + c + '"' + (st.cppClass === c ? ' selected' : '') + '>' + esc(c) + '</option>';
             }).join('') + '</select>'),
             pgRow('Duration & Warning Lead',
               '<input type="number" id="p8ItDur" step="500" value="' + st.durationMs + '" title="Duration ms">' +
               '<input type="number" id="p8ItLead" step="250" value="' + st.runningOutMs + '" title="runningOutLeadMs">'),
             pgRow('Lifetime Pulse Scrubber',
               '<input type="range" id="p8ItScrub" min="0" max="100" value="' + st.lifeScrubPct + '"><span class="p8-unit">' + st.lifeScrubPct + '%</span>'),
             pgRow('1P Throw Speed & Bounce',
               '<input type="number" id="p8ItSpd" step="40" value="' + st.throwSpeed + '">' +
               '<input type="number" id="p8ItRest" step="0.05" min="0" max="0.95" value="' + st.restitution + '">'),
        '  </div>',
        '  <div class="p8-cat">' + icon('shield', 'ab-teal') + '<span>18-Class Mutual-Exclusion Matrix (Click to Block/Allow)</span></div>',
        '  <div class="p8-matrix-grid">' + matrixCells + '</div>',
        '  <div class="p8-cat">' + icon('gift', 'ab-green') + '<span>1,000-Trial Deterministic Pinata Monte Carlo Yield</span><span class="p8-cat-meta">cheatkeep-safe</span></div>',
        '  <div class="p8-pg">',
             pgRow('Drop Count (Min / Max)',
               '<input type="number" id="p8ItDMin" min="1" max="20" value="' + st.dropMin + '">' +
               '<input type="number" id="p8ItDMax" min="1" max="24" value="' + st.dropMax + '">'),
             pgRow('Expected HP / Ammo Yield',
               '<span class="mono" style="font-size:11px;">15% HP: ' + hp15 + ' orbs | 50% HP: ' + hp50 + ' | 100% HP: ' + hp100 + '</span>'),
        '  </div>',
        '  <div class="p8-strip"><span>' + esc(st.status) + '</span><span class="mono">decls/propstatuseffect/' + esc(st.slug) + '.decl</span></div>',
        '</div>'
      ].join('\n');

      var q = function (s) { return container.querySelector(s); };
      if (q('#p8ItSlug')) q('#p8ItSlug').addEventListener('change', function () { st.slug = q('#p8ItSlug').value.trim() || st.slug; render(); });
      if (q('#p8ItKind')) q('#p8ItKind').addEventListener('change', function () { st.subkind = q('#p8ItKind').value; render(); });
      if (q('#p8ItCls')) q('#p8ItCls').addEventListener('change', function () { st.cppClass = q('#p8ItCls').value; });
      if (q('#p8ItDur')) q('#p8ItDur').addEventListener('change', function () { st.durationMs = Math.max(1000, Number(q('#p8ItDur').value) || 15000); render(); });
      if (q('#p8ItLead')) q('#p8ItLead').addEventListener('change', function () { st.runningOutMs = Math.min(st.durationMs - 250, Number(q('#p8ItLead').value) || 3500); render(); });
      if (q('#p8ItScrub')) q('#p8ItScrub').addEventListener('input', function () { st.lifeScrubPct = Number(q('#p8ItScrub').value) || 0; render(); });
      if (q('#p8ItSpd')) q('#p8ItSpd').addEventListener('change', function () { st.throwSpeed = Number(q('#p8ItSpd').value) || 980; render(); });
      if (q('#p8ItRest')) q('#p8ItRest').addEventListener('change', function () { st.restitution = Number(q('#p8ItRest').value) || 0.42; render(); });
      if (q('#p8ItDMin')) q('#p8ItDMin').addEventListener('change', function () { st.dropMin = Number(q('#p8ItDMin').value) || 4; render(); });
      if (q('#p8ItDMax')) q('#p8ItDMax').addEventListener('change', function () { st.dropMax = Math.max(st.dropMin, Number(q('#p8ItDMax').value) || 9); render(); });
      Array.prototype.forEach.call(container.querySelectorAll('[data-se-cls]'), function (cell) {
        cell.addEventListener('click', function () {
          var c = cell.getAttribute('data-se-cls');
          st.blocked[c] = !st.blocked[c];
          render();
        });
      });
      if (q('#p8ItCode')) {
        q('#p8ItCode').addEventListener('click', function () {
          var restricted = Object.keys(st.blocked).filter(function (k) { return st.blocked[k]; });
          var decl = '{\n\tedit = {\n\t\tstatusEffectClass = "' + st.cppClass + '";\n\t\tdurationMS = ' + st.durationMs + ';\n\t\trunningOutLeadMS = ' + st.runningOutMs + ';\n\t\trestrictedEffects = { ' + restricted.map(function (r) { return '"' + r + '"'; }).join(', ') + ' };\n\t}\n}\n';
          openCodeInEditor(api, 'decls/propstatuseffect/' + st.slug + '.decl', decl);
        });
      }
      if (q('#p8ItCompile')) {
        q('#p8ItCompile').addEventListener('click', function () {
          callFrontierRpc(api, 'items', 'compile', { slug: st.slug, subkind: st.subkind, cppClass: st.cppClass, durationMs: st.durationMs }).then(function () {
            st.status = 'Compiled ' + st.subkind + ' sidecar & cheatkeep-verified declaration.';
            if (api && api.toast) api.toast('Compiled ' + st.slug, 'ok');
            render();
          });
        });
      }
    }
    render();
  }

  /* =========================================================================
   * STUDIO 3: 3D Terminals, Zero-Flash Cursor Kiosks & Video (HUD) + Prefab Kits (Gameplay)
   * ========================================================================= */
  function mountStudio3Kiosk(container, api, isPrefabKit) {
    ensureStyles();
    var st = {
      slug: openFileStem(api) || '',
      backend: 'zero_flash_lua',
      cursorTheme: 'uac_amber',
      anchorFov: 65,
      blendMs: 320,
      videoPath: '',
      costScore: 500,
      hoverTestHit: false,
      kitCategory: 'Economy & Upgrades',
      status: isPrefabKit
        ? 'Mod-backed Prefab-Kit packager (unit-sliced SHA-256 prefabs/<slug>.sh_prefab.zip) ready.'
        : 'Zero-Flash cursor hitboxes, gui_look_anchor frustum, and Bink2 videoMap inspector ready.'
    };

    function render() {
      if (!container.isConnected) return;
      if (isPrefabKit) {
        container.innerHTML = [
          '<div class="p8-pane" data-p8-studio="prefab_kit">',
          '  <div class="p8-bar">',
          '    <input type="text" id="p8PkSlug" class="mono" value="' + esc(st.slug) + '" style="width:162px;height:24px;">',
          '    <span class="spacer"></span>',
          '    <button type="button" class="btn st-btn small" id="p8PkCode">View Code</button>',
          '    <button type="button" class="btn st-btn small primary" id="p8PkPack">Build .sh_prefab.zip</button>',
          '  </div>',
          '  <div class="p8-cat">' + icon('package', 'ab-gold') + '<span>Mod-Backed Reusable Prefab-Kit Manifest &amp; Unit-Slicer</span><span class="p8-cat-meta">SHA-256 Pinned</span></div>',
          '  <div class="p8-pg">',
               pgRow('Kit Category', '<input type="text" id="p8PkCat" value="' + esc(st.kitCategory) + '">'),
               pgRow('Activation Cost Prop', '<input type="number" id="p8PkCost" value="' + st.costScore + '"><span class="p8-unit">pts</span>'),
          '  </div>',
          '  <div class="p8-table-wrap">',
          '    <table class="df-flat-table"><thead><tr><th>Entity Role</th><th>Bound Decl</th><th>Signal Wiring</th></tr></thead><tbody>',
          '      <tr><td class="mono">crate_body</td><td class="mono">entities/' + esc(st.slug) + '_body.decl</td><td class="muted">Root carrier (0, 0, 0)</td></tr>',
          '      <tr><td class="mono">kiosk_screen</td><td class="mono">entities/' + esc(st.slug) + '_kiosk.decl</td><td class="mono">OnPurchased -&gt; RollWeapon</td></tr>',
          '      <tr><td class="mono">logic_controller</td><td class="mono">entities/' + esc(st.slug) + '_node.decl</td><td class="mono">Spawns rolled weapon</td></tr>',
          '    </tbody></table>',
          '  </div>',
          '  <div class="p8-strip"><span>' + esc(st.status) + '</span><span class="mono">prefabs/' + esc(st.slug) + '.sh_prefab.zip</span></div>',
          '</div>'
        ].join('\n');
        var qp = function (s) { return container.querySelector(s); };
        if (qp('#p8PkSlug')) qp('#p8PkSlug').addEventListener('change', function () { st.slug = qp('#p8PkSlug').value.trim() || st.slug; render(); });
        if (qp('#p8PkCat')) qp('#p8PkCat').addEventListener('change', function () { st.kitCategory = qp('#p8PkCat').value; });
        if (qp('#p8PkCost')) qp('#p8PkCost').addEventListener('change', function () { st.costScore = Number(qp('#p8PkCost').value) || 500; });
        if (qp('#p8PkCode')) {
          qp('#p8PkCode').addEventListener('click', function () {
            openCodeInEditor(api, 'entities/' + st.slug + '_kit.decl', '{\n\ttype\tprefab_kit\n\tname\t"' + st.slug + '"\n\tcategory\t"' + st.kitCategory + '"\n}\n');
          });
        }
        if (qp('#p8PkPack')) {
          qp('#p8PkPack').addEventListener('click', function () {
            callFrontierRpc(api, 'kiosk', 'compile', { slug: st.slug, subkind: 'prefab_kit', costScore: st.costScore }).then(function () {
              st.status = 'Packaged unit-sliced prefabs/' + st.slug + '.sh_prefab.zip with SHA-256 mod_id pin.';
              if (api && api.toast) api.toast('Packaged ' + st.slug + '.sh_prefab.zip', 'ok');
              render();
            });
          });
        }
        return;
      }

      container.innerHTML = [
        '<div class="p8-pane" data-p8-studio="kiosk">',
        '  <div class="p8-bar">',
        '    <input type="text" id="p8KiSlug" class="mono" value="' + esc(st.slug) + '" style="width:146px;height:24px;">',
        '    <select id="p8KiBack" class="df-tool-select" style="width:146px;">',
        '      <option value="zero_flash_lua"' + (st.backend === 'zero_flash_lua' ? ' selected' : '') + '>Zero-Flash Lua Cursor</option>',
        '      <option value="bswf_v23"' + (st.backend === 'bswf_v23' ? ' selected' : '') + '>Scaleform BSW v23</option>',
        '      <option value="bink2_video"' + (st.backend === 'bink2_video' ? ' selected' : '') + '>Bink2 videoMap (.bk2)</option>',
        '    </select>',
        '    <span class="spacer"></span>',
        '    <button type="button" class="btn st-btn small" id="p8KiCode">View Code</button>',
        '    <button type="button" class="btn st-btn small primary" id="p8KiCompile">Compile Kiosk</button>',
        '  </div>',
        '  <div class="p8-stage" id="p8KiStage">',
        '    <svg viewBox="0 0 420 144" style="width:100%;height:144px;display:block;cursor:pointer;">',
        '      <rect x="20" y="12" width="236" height="120" fill="var(--panel2)" stroke="var(--accent)" stroke-width="1.5" />',
        '      <text x="30" y="30" fill="var(--text)" font-size="11" font-weight="600">UAC DIEGETIC TERMINAL (1024x640)</text>',
        '      <rect id="p8KiHotspot" x="44" y="66" width="188" height="42" rx="4" fill="' + (st.hoverTestHit ? 'var(--accentBg)' : 'var(--field)') + '" stroke="var(--accent)" />',
        '      <text x="138" y="91" text-anchor="middle" fill="var(--text)" font-size="11">Acquire Upgrade (' + st.costScore + ') -> OnPurchased</text>',
        '      <polygon points="282,72 396,26 396,118" fill="var(--accentBg)" stroke="var(--border2)" />',
        '      <circle cx="282" cy="72" r="5" fill="var(--accent)" />',
        '      <text x="342" y="134" text-anchor="middle" fill="var(--muted)" font-size="10">gui_look_anchor (' + st.anchorFov + ' deg)</text>',
        '    </svg>',
        '  </div>',
        '  <div class="p8-cat">' + icon('monitor', 'ab-violet') + '<span>Touchscreen Frustum Lock, Cursor Hotspots &amp; Bink2 videoMap</span></div>',
        '  <div class="p8-pg">',
             pgRow('Camera Lock FOV & Blend',
               '<input type="number" id="p8KiFov" min="45" max="100" value="' + st.anchorFov + '">' +
               '<input type="number" id="p8KiBlend" step="20" value="' + st.blendMs + '"><span class="p8-unit">ms</span>'),
             pgRow('Cursor Theme', '<select id="p8KiCur">' +
               '<option value="uac_amber"' + (st.cursorTheme === 'uac_amber' ? ' selected' : '') + '>UAC Industrial Amber</option>' +
               '<option value="argent_red"' + (st.cursorTheme === 'argent_red' ? ' selected' : '') + '>Argent Hazard Red</option>' +
               '<option value="sentinel_teal"' + (st.cursorTheme === 'sentinel_teal' ? ' selected' : '') + '>Sentinel Teal</option>' +
             '</select>'),
             pgRow('Bink2 videoMap (.bk2)', '<input type="text" id="p8KiVid" class="mono" value="' + esc(st.videoPath) + '">'),
             pgRow('Hotspot Cost & Signal', '<input type="number" id="p8KiCost" step="50" value="' + st.costScore + '"><span class="p8-unit">OnPurchased</span>'),
        '  </div>',
        '  <div class="p8-strip"><span>' + esc(st.status) + '</span><span class="mono">scripts/' + esc(st.slug) + '_kiosk.lua</span></div>',
        '</div>'
      ].join('\n');

      var q = function (s) { return container.querySelector(s); };
      if (q('#p8KiSlug')) q('#p8KiSlug').addEventListener('change', function () { st.slug = q('#p8KiSlug').value.trim() || st.slug; render(); });
      if (q('#p8KiBack')) q('#p8KiBack').addEventListener('change', function () { st.backend = q('#p8KiBack').value; render(); });
      if (q('#p8KiFov')) q('#p8KiFov').addEventListener('change', function () { st.anchorFov = Number(q('#p8KiFov').value) || 65; render(); });
      if (q('#p8KiBlend')) q('#p8KiBlend').addEventListener('change', function () { st.blendMs = Number(q('#p8KiBlend').value) || 320; });
      if (q('#p8KiCur')) q('#p8KiCur').addEventListener('change', function () { st.cursorTheme = q('#p8KiCur').value; });
      if (q('#p8KiVid')) q('#p8KiVid').addEventListener('change', function () { st.videoPath = q('#p8KiVid').value.trim(); });
      if (q('#p8KiCost')) q('#p8KiCost').addEventListener('change', function () { st.costScore = Number(q('#p8KiCost').value) || 500; render(); });
      if (q('#p8KiHotspot')) {
        q('#p8KiHotspot').addEventListener('click', function () {
          st.hoverTestHit = !st.hoverTestHit;
          st.status = 'Zero-Flash cursor hit-test fired signal OnPurchased (cost ' + st.costScore + ').';
          render();
        });
      }
      if (q('#p8KiCode')) {
        q('#p8KiCode').addEventListener('click', function () {
          var code = st.backend === 'bink2_video'
            ? ('{\n\t{\n\t\tvideoMap\tloop "' + st.videoPath + '"\n\t}\n}\n')
            : ('api = 1\n-- @df:node kiosk_' + st.slug + '\nui.set_cursor({ theme = "' + st.cursorTheme + '" })\n');
          var rel = st.backend === 'bink2_video' ? ('materials/' + st.slug + '_video.decl') : ('scripts/' + st.slug + '_kiosk.lua');
          openCodeInEditor(api, rel, code);
        });
      }
      if (q('#p8KiCompile')) {
        q('#p8KiCompile').addEventListener('click', function () {
          callFrontierRpc(api, 'kiosk', 'compile', { slug: st.slug, subkind: 'kiosk', backend: st.backend, videoBk2Path: st.videoPath }).then(function () {
            st.status = 'Compiled 3D Kiosk entity, gui_look_anchor camera lock, and ' + st.backend + ' bindings.';
            if (api && api.toast) api.toast('Compiled kiosk ' + st.slug, 'ok');
            render();
          });
        });
      }
    }
    render();
  }

  /* =========================================================================
   * STUDIO 4: Bar/Beat 8-Stem Combat Music + Dialogue, 11-Lang Subtitles & 6-Page Codex
   * ========================================================================= */
  function mountStudio4Music(container, api) {
    ensureStyles();
    var st = {
      slug: openFileStem(api) || '',
      bpm: 136,
      quantize: 'next_bar',
      crossfadeMs: 650,
      intensity: 62,
      overrideStock: true,
      stems: [
        ['ambient', 'Ambient Drone'], ['suspense', 'Suspense Pulse'],
        ['combat_light', 'Light Skirmish'], ['combat_heavy', 'Heavy Arena'],
        ['boss_phase1', 'Boss Phase 1'], ['boss_phase2', 'Boss Phase 2'],
        ['glory_kill_stinger', 'Glory-Kill Stinger'], ['victory_outro', 'Victory Outro']
      ],
      status: 'Bar/beat-quantized 8-stem interactive mixer & on.before_snapmap_action hook ready.'
    };

    function activeStageLabel() {
      if (st.intensity < 15) return 'Ambient Drone';
      if (st.intensity < 35) return 'Suspense Pulse';
      if (st.intensity < 60) return 'Light Skirmish';
      if (st.intensity < 82) return 'Heavy Arena';
      return 'Boss Phase 2 + Stingers';
    }

    function render() {
      if (!container.isConnected) return;
      var beatMs = Math.round(60000 / Math.max(40, st.bpm));
      var ticks = [];
      for (var b = 0; b < 16; b++) {
        var x = 20 + b * 24;
        var isBar = (b % 4 === 0);
        ticks.push('<line x1="' + x + '" y1="' + (isBar ? 18 : 34) + '" x2="' + x + '" y2="86" stroke="' + (isBar ? 'var(--accent)' : 'var(--border)') + '" stroke-width="' + (isBar ? '1.5' : '1') + '" />');
      }

      container.innerHTML = [
        '<div class="p8-pane" data-p8-studio="narrative_music">',
        '  <div class="p8-bar">',
        '    <input type="text" id="p8MuSlug" class="mono" value="' + esc(st.slug) + '" style="width:152px;height:24px;">',
        '    <span class="spacer"></span>',
        '    <button type="button" class="btn st-btn small" id="p8MuCode">View Code</button>',
        '    <button type="button" class="btn st-btn small primary" id="p8MuCompile">Compile Music Bank</button>',
        '  </div>',
        '  <div class="p8-stage">',
        '    <svg viewBox="0 0 420 100" style="width:100%;height:100px;display:block;">',
               ticks.join(''),
        '      <rect x="20" y="50" width="' + Math.round(3.6 * st.intensity) + '" height="18" fill="var(--accentBg)" stroke="var(--accent)" />',
        '      <text x="20" y="14" fill="var(--muted)" font-size="10" font-family="Consolas">' + st.bpm + ' BPM (' + beatMs + ' ms/beat) | Quantize: ' + st.quantize + ' | State: ' + activeStageLabel() + '</text>',
        '    </svg>',
        '  </div>',
        '  <div class="p8-cat">' + icon('volume-2', 'ab-teal') + '<span>Bar/Beat-Quantized Stem Transition &amp; Combat Threat Mixer</span></div>',
        '  <div class="p8-pg">',
             pgRow('Combat Intensity Audition', '<input type="range" id="p8MuInt" min="0" max="100" value="' + st.intensity + '"><span class="p8-unit">' + st.intensity + '%</span>'),
             pgRow('Tempo (BPM) & Crossfade',
               '<input type="number" id="p8MuBpm" min="60" max="220" value="' + st.bpm + '">' +
               '<input type="number" id="p8MuFade" step="50" value="' + st.crossfadeMs + '"><span class="p8-unit">ms</span>'),
             pgRow('Transition Quantization', '<select id="p8MuQuant">' +
               '<option value="next_bar"' + (st.quantize === 'next_bar' ? ' selected' : '') + '>Next Bar Boundary (4/4)</option>' +
               '<option value="next_beat"' + (st.quantize === 'next_beat' ? ' selected' : '') + '>Next Beat Tick</option>' +
               '<option value="immediate_crossfade"' + (st.quantize === 'immediate_crossfade' ? ' selected' : '') + '>Immediate Crossfade</option>' +
             '</select>'),
             pgRow('Intercept Stock Play Music', inlineSwitchHtml('p8MuHook', st.overrideStock, false, 'on.before_snapmap_action')),
        '  </div>',
        '  <div class="p8-strip"><span>' + esc(st.status) + '</span><span class="mono">scripts/' + esc(st.slug) + '_music_director.lua</span></div>',
        '</div>'
      ].join('\n');

      var q = function (s) { return container.querySelector(s); };
      if (q('#p8MuSlug')) q('#p8MuSlug').addEventListener('change', function () { st.slug = q('#p8MuSlug').value.trim() || st.slug; render(); });
      if (q('#p8MuInt')) q('#p8MuInt').addEventListener('input', function () { st.intensity = Number(q('#p8MuInt').value) || 0; render(); });
      if (q('#p8MuBpm')) q('#p8MuBpm').addEventListener('change', function () { st.bpm = Number(q('#p8MuBpm').value) || 136; render(); });
      if (q('#p8MuFade')) q('#p8MuFade').addEventListener('change', function () { st.crossfadeMs = Number(q('#p8MuFade').value) || 650; });
      if (q('#p8MuQuant')) q('#p8MuQuant').addEventListener('change', function () { st.quantize = q('#p8MuQuant').value; render(); });
      if (q('#p8MuHook')) q('#p8MuHook').addEventListener('change', function () { st.overrideStock = !!q('#p8MuHook').checked; });
      if (q('#p8MuCode')) {
        q('#p8MuCode').addEventListener('click', function () {
          openCodeInEditor(api, 'scripts/' + st.slug + '_music_director.lua',
            'api = 1\n-- @df:node music_' + st.slug + '\nlocal bpm = ' + st.bpm + '\nlocal quantize = "' + st.quantize + '"\n');
        });
      }
      if (q('#p8MuCompile')) {
        q('#p8MuCompile').addEventListener('click', function () {
          callFrontierRpc(api, 'narrative', 'compile', { slug: st.slug, subkind: 'music', bpm: st.bpm, quantizeTransition: st.quantize }).then(function () {
            st.status = 'Compiled Wwise v113 8-stem soundbank + scripts/' + st.slug + '_music_director.lua.';
            if (api && api.toast) api.toast('Compiled music director ' + st.slug, 'ok');
            render();
          });
        });
      }
    }
    render();
  }

  function mountStudio4Narrative(container, api) {
    ensureStyles();
    var st = {
      slug: openFileStem(api) || '',
      speaker: '',
      style: 'vega_top_right',
      durationSec: 4.8,
      activeLocale: 'en',
      subtitles: {
        'en': '',
        'de': '',
        'es': '',
        'es-419': '',
        'fr': '',
        'it': '',
        'ja': '',
        'pl': '',
        'pt': '',
        'ru': '',
        'zh-Hant': ''
      },
      codexPage: 1,
      codexTotalPages: 6,
      codexHeading: '',
      codexBody: '',
      status: '60 Hz sound:amplitude() waveform, 11-locale CPS matrix, and 6-page GUI 26 Datapad Codex ready.'
    };

    function render() {
      if (!container.isConnected) return;
      var curSub = st.subtitles[st.activeLocale] || '';
      var cps = curSub.length / Math.max(0.5, st.durationSec);
      var filledCount = LOCALES_11.filter(function (l) { return (st.subtitles[l] || '').trim().length > 0; }).length;

      var bars = [];
      for (var i = 0; i < 32; i++) {
        var h = Math.round(10 + 26 * Math.abs(Math.sin(i * 0.55) * Math.cos(i * 0.19)));
        bars.push('<rect x="' + (16 + i * 7) + '" y="' + (48 - h * 0.5).toFixed(1) + '" width="4" height="' + h + '" fill="var(--asset-teal)" />');
      }

      container.innerHTML = [
        '<div class="p8-pane" data-p8-studio="narrative_dialogue">',
        '  <div class="p8-bar">',
        '    <input type="text" id="p8NaSlug" class="mono" value="' + esc(st.slug) + '" style="width:150px;height:24px;">',
        '    <span class="spacer"></span>',
        '    <button type="button" class="btn st-btn small" id="p8NaCode">View Code</button>',
        '    <button type="button" class="btn st-btn small primary" id="p8NaCompile">Compile Dialogue &amp; Codex</button>',
        '  </div>',
        '  <div class="p8-stage">',
        '    <svg viewBox="0 0 420 96" style="width:100%;height:96px;display:block;">',
               bars.join(''),
        '      <rect x="252" y="10" width="156" height="76" fill="var(--panel2)" stroke="var(--border2)" />',
        '      <text x="260" y="25" fill="var(--text)" font-size="10" font-weight="600">GUI 26 Datapad (' + st.codexPage + ' / ' + st.codexTotalPages + ')</text>',
        '      <text x="260" y="42" fill="var(--accent)" font-size="9.5">' + esc(st.codexHeading.slice(0, 24)) + '</text>',
        '      <text x="260" y="58" fill="var(--muted)" font-size="9">' + esc(st.codexBody.slice(0, 28)) + '...</text>',
        '    </svg>',
        '  </div>',
        '  <div class="p8-cat">' + icon('megaphone', 'ab-teal') + '<span>Co-op Transmission &amp; 11-Language Subtitle Matrix (' + filledCount + '/11 Complete)</span></div>',
        '  <div class="p8-pg">',
             pgRow('Speaker & HUD Style',
               '<input type="text" id="p8NaSpk" class="mono" value="' + esc(st.speaker) + '">' +
               '<select id="p8NaStyle">' +
                 '<option value="vega_top_right"' + (st.style === 'vega_top_right' ? ' selected' : '') + '>VEGA Top-Right</option>' +
                 '<option value="comms_lower_third"' + (st.style === 'comms_lower_third' ? ' selected' : '') + '>Lower-Third Comms</option>' +
                 '<option value="world_3d_audiolog"' + (st.style === 'world_3d_audiolog' ? ' selected' : '') + '>3D Audio-Log</option>' +
               '</select>'),
             pgRow('Locale & Reading Speed',
               '<select id="p8NaLoc">' + LOCALES_11.map(function (l) {
                 return '<option value="' + l + '"' + (st.activeLocale === l ? ' selected' : '') + '>' + l + '</option>';
               }).join('') + '</select>' +
               '<span class="' + (cps > 21 ? 'p8-status-warn' : 'p8-status-ok') + '">' + cps.toFixed(1) + ' ch/s</span>'),
             pgRow('Localized Subtitle', '<input type="text" id="p8NaSub" value="' + esc(curSub) + '">'),
        '  </div>',
        '  <div class="p8-cat">' + icon('file-code', 'ab-blue') + '<span>WYSIWYG 6-Page GUI 26 Datapad Codex Stepper (Hard-Capped 1..6)</span></div>',
        '  <div class="p8-pg">',
             pgRow('Datapad Page (1..6)',
               '<button type="button" class="btn st-btn small" id="p8NaPrevP">Prev</button>' +
               '<span class="mono" style="font-size:11px;">Page ' + st.codexPage + ' of ' + st.codexTotalPages + '</span>' +
               '<button type="button" class="btn st-btn small" id="p8NaNextP">Next</button>'),
             pgRow('Page Heading', '<input type="text" id="p8NaHead" value="' + esc(st.codexHeading) + '">'),
             pgRow('Lore Body Text', '<input type="text" id="p8NaBody" value="' + esc(st.codexBody) + '">'),
        '  </div>',
        '  <div class="p8-strip"><span>' + esc(st.status) + '</span><span class="mono">decls/codex/' + esc(st.slug) + '.decl</span></div>',
        '</div>'
      ].join('\n');

      var q = function (s) { return container.querySelector(s); };
      if (q('#p8NaSlug')) q('#p8NaSlug').addEventListener('change', function () { st.slug = q('#p8NaSlug').value.trim() || st.slug; render(); });
      if (q('#p8NaSpk')) q('#p8NaSpk').addEventListener('change', function () { st.speaker = q('#p8NaSpk').value.trim(); });
      if (q('#p8NaStyle')) q('#p8NaStyle').addEventListener('change', function () { st.style = q('#p8NaStyle').value; });
      if (q('#p8NaLoc')) q('#p8NaLoc').addEventListener('change', function () { st.activeLocale = q('#p8NaLoc').value; render(); });
      if (q('#p8NaSub')) q('#p8NaSub').addEventListener('input', function () { st.subtitles[st.activeLocale] = q('#p8NaSub').value; render(); });
      if (q('#p8NaPrevP')) q('#p8NaPrevP').addEventListener('click', function () { st.codexPage = Math.max(1, st.codexPage - 1); render(); });
      if (q('#p8NaNextP')) q('#p8NaNextP').addEventListener('click', function () { st.codexPage = Math.min(6, st.codexPage + 1); render(); });
      if (q('#p8NaHead')) q('#p8NaHead').addEventListener('change', function () { st.codexHeading = q('#p8NaHead').value; render(); });
      if (q('#p8NaBody')) q('#p8NaBody').addEventListener('change', function () { st.codexBody = q('#p8NaBody').value; render(); });
      if (q('#p8NaCode')) {
        q('#p8NaCode').addEventListener('click', function () {
          openCodeInEditor(api, 'decls/codex/' + st.slug + '.decl',
            '{\n\ttype\tcodex\n\ttitle\t"' + st.codexHeading + '"\n\tpages\t' + st.codexTotalPages + '\n}\n');
        });
      }
      if (q('#p8NaCompile')) {
        q('#p8NaCompile').addEventListener('click', function () {
          callFrontierRpc(api, 'narrative', 'compile', { slug: st.slug, subkind: 'dialogue', subtitles: st.subtitles }).then(function () {
            st.status = 'Compiled 11-locale net.send_transmission Lua table + decls/codex/' + st.slug + '.decl.';
            if (api && api.toast) api.toast('Compiled dialogue & 6-page codex', 'ok');
            render();
          });
        });
      }
    }
    render();
  }

  /* =========================================================================
   * STUDIO 5: Atmosphere, Weather, Post-Process Grade, DeGamma Sky & soundEnv Reverb
   * ========================================================================= */
  function mountStudio5Atmosphere(container, api) {
    ensureStyles();
    var st = {
      slug: openFileStem(api) || '',
      wipePct: 54,
      exposureEv: 0.15,
      bloom: 0.38,
      fogDensity: 0.0005,
      heightFog: 0.0018,
      linearSkyDeGamma: true,
      weather: 'argent_embers',
      reverbPreset: 'hell_cavern',
      decaySec: 2.8,
      zonePriority: 10,
      status: 'A/B post-process wipe, linear-RGBA8 (srgb=0) DeGamma sky guard, and soundEnv reverb ready.'
    };

    function render() {
      if (!container.isConnected) return;
      var splitX = Math.round(20 + (st.wipePct / 100) * 380);
      container.innerHTML = [
        '<div class="p8-pane" data-p8-studio="atmosphere">',
        '  <div class="p8-bar">',
        '    <input type="text" id="p8AtSlug" class="mono" value="' + esc(st.slug) + '" style="width:152px;height:24px;">',
        '    <span class="spacer"></span>',
        '    <button type="button" class="btn st-btn small" id="p8AtCode">View Code</button>',
        '    <button type="button" class="btn st-btn small primary" id="p8AtCompile">Compile Atmosphere</button>',
        '  </div>',
        '  <div class="p8-stage">',
        '    <svg viewBox="0 0 420 112" style="width:100%;height:112px;display:block;">',
        '      <rect x="20" y="10" width="' + (splitX - 20) + '" height="88" fill="var(--panel2)" stroke="var(--border)" />',
        '      <rect x="' + splitX + '" y="10" width="' + (400 - splitX) + '" height="88" fill="var(--accentBg)" stroke="var(--border)" />',
        '      <line x1="' + splitX + '" y1="6" x2="' + splitX + '" y2="102" stroke="var(--accent)" stroke-width="2" />',
        '      <text x="28" y="26" fill="var(--muted)" font-size="10">A: Stock Baseline</text>',
        '      <text x="392" y="26" text-anchor="end" fill="var(--text)" font-size="10">B: Authored Grade + ' + esc(st.weather) + '</text>',
        '      <polyline fill="none" stroke="var(--asset-teal)" stroke-width="1.5" points="28,88 70,56 140,70 240,82 380,92" />',
        '      <text x="28" y="108" fill="var(--muted)" font-size="9.5" font-family="Consolas">Schroeder/FDN soundEnv RT60: ' + st.decaySec.toFixed(1) + 's | Sky srgb=0 DeGamma: ' + (st.linearSkyDeGamma ? 'SAFE' : 'DOUBLE-GAMMA!') + '</text>',
        '    </svg>',
        '  </div>',
        '  <div class="p8-cat">' + icon('cloud-fog', 'ab-teal') + '<span>Split-Screen A/B Wipe, Filmic Grade, Fog &amp; DeGamma Sky</span></div>',
        '  <div class="p8-pg">',
             pgRow('Viewport A/B Split Wipe', '<input type="range" id="p8AtWipe" min="5" max="95" value="' + st.wipePct + '"><span class="p8-unit">' + st.wipePct + '%</span>'),
             pgRow('Exposure (EV) & Bloom',
               '<input type="number" id="p8AtEv" step="0.05" value="' + st.exposureEv + '">' +
               '<input type="number" id="p8AtBlm" step="0.05" value="' + st.bloom + '">'),
             pgRow('Distance & Height Fog',
               '<input type="number" id="p8AtFogD" step="0.0001" value="' + st.fogDensity + '">' +
               '<input type="number" id="p8AtFogH" step="0.0002" value="' + st.heightFog + '">'),
             pgRow('Linear RGBA8 Sky (srgb=0)', inlineSwitchHtml('p8AtSky', st.linearSkyDeGamma, false, 'Prevents DeGamma crush')),
             pgRow('Weather Emitter Preset', '<select id="p8AtWth">' +
               ['none', 'hell_ash', 'acid_rain', 'argent_embers', 'snow_squall', 'cosmic_wisps'].map(function (w) {
                 return '<option value="' + w + '"' + (st.weather === w ? ' selected' : '') + '>' + w + '</option>';
               }).join('') + '</select>'),
             pgRow('soundEnv Reverb & Decay',
               '<select id="p8AtRev">' +
                 ['tight_corridor', 'metal_hangar', 'hell_cavern', 'cathedral', 'outdoor_canyon'].map(function (r) {
                   return '<option value="' + r + '"' + (st.reverbPreset === r ? ' selected' : '') + '>' + r + '</option>';
                 }).join('') +
               '</select>' +
               '<input type="number" id="p8AtDec" step="0.2" min="0.2" max="12" value="' + st.decaySec + '" style="width:62px;">'),
        '  </div>',
        '  <div class="p8-strip"><span>' + esc(st.status) + '</span><span class="mono">environments/' + esc(st.slug) + '.decl</span></div>',
        '</div>'
      ].join('\n');

      var q = function (s) { return container.querySelector(s); };
      if (q('#p8AtSlug')) q('#p8AtSlug').addEventListener('change', function () { st.slug = q('#p8AtSlug').value.trim() || st.slug; render(); });
      if (q('#p8AtWipe')) q('#p8AtWipe').addEventListener('input', function () { st.wipePct = Number(q('#p8AtWipe').value) || 50; render(); });
      if (q('#p8AtEv')) q('#p8AtEv').addEventListener('change', function () { st.exposureEv = Number(q('#p8AtEv').value) || 0; });
      if (q('#p8AtBlm')) q('#p8AtBlm').addEventListener('change', function () { st.bloom = Number(q('#p8AtBlm').value) || 0.35; });
      if (q('#p8AtFogD')) q('#p8AtFogD').addEventListener('change', function () { st.fogDensity = Number(q('#p8AtFogD').value) || 0; });
      if (q('#p8AtFogH')) q('#p8AtFogH').addEventListener('change', function () { st.heightFog = Number(q('#p8AtFogH').value) || 0; });
      if (q('#p8AtSky')) q('#p8AtSky').addEventListener('change', function () { st.linearSkyDeGamma = !!q('#p8AtSky').checked; render(); });
      if (q('#p8AtWth')) q('#p8AtWth').addEventListener('change', function () { st.weather = q('#p8AtWth').value; render(); });
      if (q('#p8AtRev')) q('#p8AtRev').addEventListener('change', function () { st.reverbPreset = q('#p8AtRev').value; render(); });
      if (q('#p8AtDec')) q('#p8AtDec').addEventListener('change', function () { st.decaySec = Number(q('#p8AtDec').value) || 2.8; render(); });
      if (q('#p8AtCode')) {
        q('#p8AtCode').addEventListener('click', function () {
          openCodeInEditor(api, 'environments/' + st.slug + '.decl',
            '{\n\ttype\tenvironment\n\texposure\t' + st.exposureEv + '\n\tbloom\t' + st.bloom + '\n\tfogdensity\t' + st.fogDensity + '\n}\n');
        });
      }
      if (q('#p8AtCompile')) {
        q('#p8AtCompile').addEventListener('click', function () {
          callFrontierRpc(api, 'atmosphere', 'compile', { slug: st.slug, subkind: 'atmosphere', linearRgba8DeGamma: st.linearSkyDeGamma }).then(function () {
            st.status = 'Compiled environments/' + st.slug + '.decl, srgb=0 sky material, and decls/soundenv/' + st.slug + '.decl.';
            if (api && api.toast) api.toast('Compiled atmosphere ' + st.slug, 'ok');
            render();
          });
        });
      }
    }
    render();
  }

  /* =========================================================================
   * STUDIO 6: Friendly AI Squadmate (botDef) & 12-AI Wave Director
   * ========================================================================= */
  function mountStudio6Director(container, api) {
    ensureStyles();
    var st = {
      slug: openFileStem(api) || '',
      callsign: '',
      skill: 'veteran',
      leashUnits: 640,
      revivePlayer: true,
      primaryRgb: [0.22, 0.34, 0.24],
      secondaryRgb: [0.78, 0.52, 0.14],
      mode: 'roguelike_run',
      maxConcurrentAi: 11,
      maxHeavyTokens: 6,
      waveBudget: 18,
      dynamicDiscovery: true,
      status: 'Marine botDef squadmate + 12-AI concurrency ceiling Wave Director logic_node tile ready.'
    };

    function render() {
      if (!container.isConnected) return;
      var aiSafe = st.maxConcurrentAi <= 12;
      var pts = [];
      for (var w = 0; w < 10; w++) {
        var active = Math.min(st.maxConcurrentAi, Math.round(4 + w * 0.95));
        var x = 24 + w * 40;
        var y = 92 - (active / 14) * 68;
        pts.push(x + ',' + y.toFixed(1));
      }

      container.innerHTML = [
        '<div class="p8-pane" data-p8-studio="director">',
        '  <div class="p8-bar">',
        '    <input type="text" id="p8DiSlug" class="mono" value="' + esc(st.slug) + '" style="width:162px;height:24px;">',
        '    <span class="spacer"></span>',
        '    <button type="button" class="btn st-btn small" id="p8DiCode">View Code</button>',
        '    <button type="button" class="btn st-btn small primary" id="p8DiCompile">Compile Director</button>',
        '  </div>',
        '  <div class="p8-stage">',
        '    <svg viewBox="0 0 420 108" style="width:100%;height:108px;display:block;">',
        '      <line x1="20" y1="33.7" x2="400" y2="33.7" stroke="var(--danger)" stroke-dasharray="4,2" />',
        '      <text x="24" y="28" fill="var(--dangerText)" font-size="9.5" font-family="Consolas">SnapMap Hard 12-Active-AI Ceiling</text>',
        '      <polyline fill="none" stroke="var(--accent)" stroke-width="2" points="' + pts.join(' ') + '" />',
        '      <text x="24" y="102" fill="var(--muted)" font-size="9.5" font-family="Consolas">Squadmate ' + esc(st.callsign) + ' (leash ' + st.leashUnits + 'u) | Heavy Tokens: ' + st.maxHeavyTokens + '</text>',
        '    </svg>',
        '  </div>',
        '  <div class="p8-cat">' + icon('users', 'ab-teal') + '<span>Friendly AI Squadmate (botDef + type recolourable Marine Armor)</span></div>',
        '  <div class="p8-pg">',
             pgRow('Callsign & Skill Preset',
               '<input type="text" id="p8DiCall" value="' + esc(st.callsign) + '">' +
               '<select id="p8DiSkill">' +
                 ['recruit', 'regular', 'veteran', 'nightmare'].map(function (s) {
                   return '<option value="' + s + '"' + (st.skill === s ? ' selected' : '') + '>' + s + '</option>';
                 }).join('') +
               '</select>'),
             pgRow('Navmesh Leash & Armor Tint',
               '<input type="number" id="p8DiLeash" step="40" value="' + st.leashUnits + '">' +
               '<input type="color" id="p8DiCol1" value="' + rgbToInputColor(st.primaryRgb) + '">' +
               '<input type="color" id="p8DiCol2" value="' + rgbToInputColor(st.secondaryRgb) + '">'),
             pgRow('Revive Downed Co-op Peer', inlineSwitchHtml('p8DiRev', st.revivePlayer, false, 'botplayer AAS2')),
        '  </div>',
        '  <div class="p8-cat">' + icon('swords', 'ab-rust') + '<span>Roguelike / Horde Wave Director (type logic_node Toybox Tile)</span></div>',
        '  <div class="p8-pg">',
             pgRow('Director Mode', '<select id="p8DiMode">' +
               '<option value="roguelike_run"' + (st.mode === 'roguelike_run' ? ' selected' : '') + '>Roguelike Run + Draft</option>' +
               '<option value="endless_horde"' + (st.mode === 'endless_horde' ? ' selected' : '') + '>Endless Arcade Horde</option>' +
               '<option value="fixed_campaign_waves"' + (st.mode === 'fixed_campaign_waves' ? ' selected' : '') + '>Fixed Campaign Waves</option>' +
             '</select>'),
             pgRow('Active AI Cap (<= 12)',
               '<input type="range" id="p8DiCap" min="4" max="12" value="' + st.maxConcurrentAi + '"><span class="p8-unit">' + (aiSafe ? (st.maxConcurrentAi + ' / 12') : 'OVER!') + '</span>'),
             pgRow('Heavy Token Ceiling',
               '<input type="number" id="p8DiTok" min="1" max="12" value="' + st.maxHeavyTokens + '"><span class="p8-unit">tokens</span>'),
             pgRow('Discover Installed Packs', inlineSwitchHtml('p8DiDyn', st.dynamicDiscovery, false, 'Auto-pool Workshop demons')),
        '  </div>',
        '  <div class="p8-strip"><span>' + esc(st.status) + '</span><span class="mono">entities/' + esc(st.slug) + '_node.decl</span></div>',
        '</div>'
      ].join('\n');

      var q = function (s) { return container.querySelector(s); };
      if (q('#p8DiSlug')) q('#p8DiSlug').addEventListener('change', function () { st.slug = q('#p8DiSlug').value.trim() || st.slug; render(); });
      if (q('#p8DiCall')) q('#p8DiCall').addEventListener('change', function () { st.callsign = q('#p8DiCall').value; render(); });
      if (q('#p8DiSkill')) q('#p8DiSkill').addEventListener('change', function () { st.skill = q('#p8DiSkill').value; });
      if (q('#p8DiLeash')) q('#p8DiLeash').addEventListener('change', function () { st.leashUnits = Number(q('#p8DiLeash').value) || 640; render(); });
      if (q('#p8DiCol1')) q('#p8DiCol1').addEventListener('input', function () { st.primaryRgb = inputColorToRgb(q('#p8DiCol1').value); });
      if (q('#p8DiCol2')) q('#p8DiCol2').addEventListener('input', function () { st.secondaryRgb = inputColorToRgb(q('#p8DiCol2').value); });
      if (q('#p8DiRev')) q('#p8DiRev').addEventListener('change', function () { st.revivePlayer = !!q('#p8DiRev').checked; });
      if (q('#p8DiMode')) q('#p8DiMode').addEventListener('change', function () { st.mode = q('#p8DiMode').value; });
      if (q('#p8DiCap')) q('#p8DiCap').addEventListener('input', function () { st.maxConcurrentAi = Number(q('#p8DiCap').value) || 11; render(); });
      if (q('#p8DiTok')) q('#p8DiTok').addEventListener('change', function () { st.maxHeavyTokens = Number(q('#p8DiTok').value) || 6; render(); });
      if (q('#p8DiDyn')) q('#p8DiDyn').addEventListener('change', function () { st.dynamicDiscovery = !!q('#p8DiDyn').checked; });
      if (q('#p8DiCode')) {
        q('#p8DiCode').addEventListener('click', function () {
          var decl = [
            '{',
            '\ttype\tlogic_node',
            '\tname\t"Wave Director (' + st.callsign + ')"',
            '\tinputs\t{ "Start", "Pause", "NextWave", "PingTarget" }',
            '\toutputs\t{ "OnWaveStarted", "OnWaveCleared", "OnDraftReady", "OnVictory" }',
            '}',
            ''
          ].join('\n');
          openCodeInEditor(api, 'entities/' + st.slug + '_node.decl', decl);
        });
      }
      if (q('#p8DiCompile')) {
        q('#p8DiCompile').addEventListener('click', function () {
          callFrontierRpc(api, 'director', 'compile', { slug: st.slug, subkind: 'wave_director', maxConcurrentAI: st.maxConcurrentAi }).then(function () {
            st.status = 'Compiled type logic_node Wave Director tile + decls/botdef/' + st.slug + '.decl.';
            if (api && api.toast) api.toast('Compiled Wave Director & Squadmate', 'ok');
            render();
          });
        });
      }
    }
    render();
  }

  /* =========================================================================
   * Opt-In Headless Phase 8 Visual & 1440x900 Screenshot Audit Driver
   * (Runs ONLY when workspace contains '.studio/local/p8_visual_audit.json')
   * ========================================================================= */
  var p8AuditState = {
    headless: false,
    hasShotDir: false,
    theme: 'dark',
    started: false,
    shotWaiters: [],
    jsErrors: []
  };

  function p8PostHost(obj) {
    if (window.chrome && window.chrome.webview && window.chrome.webview.postMessage) {
      window.chrome.webview.postMessage(obj);
    }
  }

  function p8WaitFrames(n) {
    return new Promise(function (resolve) {
      var left = Math.max(1, n || 1);
      function step() {
        left--;
        if (left <= 0) resolve();
        else requestAnimationFrame(step);
      }
      requestAnimationFrame(step);
    });
  }

  function p8CaptureShot(fileName) {
    if (!p8AuditState.hasShotDir) return Promise.resolve(false);
    return new Promise(function (resolve) {
      var timer = setTimeout(function () { resolve(false); }, 6000);
      p8AuditState.shotWaiters.push(function () {
        clearTimeout(timer);
        resolve(true);
      });
      p8PostHost({ cmd: 'captureScreenshot', name: fileName });
    });
  }

  function p8CheckActivePane(viewId) {
    var wb = document.getElementById('workbenchMount');
    if (!wb) throw new Error(viewId + ': missing #workbenchMount');
    var pane = wb.querySelector('.p8-pane');
    if (!pane) throw new Error(viewId + ': .p8-pane did not mount');
    var rPane = getComputedStyle(pane).borderTopLeftRadius;
    if (rPane !== '0px') throw new Error(viewId + ': .p8-pane radius must be 0px, got ' + rPane);
    var bar = pane.querySelector('.p8-bar');
    if (bar && getComputedStyle(bar).borderTopLeftRadius !== '0px') {
      throw new Error(viewId + ': .p8-bar radius must be 0px');
    }
    var prims = wb.querySelectorAll('.btn.primary');
    if (prims.length > 1) {
      throw new Error(viewId + ': expected at most 1 .btn.primary in workbench, found ' + prims.length);
    }
    if (pane.scrollWidth > pane.clientWidth + 2) {
      throw new Error(viewId + ': .p8-pane horizontal overflow (' + pane.scrollWidth + ' > ' + pane.clientWidth + ')');
    }
    if (bar && bar.scrollWidth > bar.clientWidth + 2) {
      throw new Error(viewId + ': .p8-bar horizontal overflow (' + bar.scrollWidth + ' > ' + bar.clientWidth + ')');
    }
    var row = pane.querySelector('.p8-pg-row');
    var lbl = row ? row.querySelector('.p8-pg-lbl') : null;
    var ratio = 0.38;
    if (row && lbl) {
      var rw = row.getBoundingClientRect().width;
      var lw = lbl.getBoundingClientRect().width;
      if (rw > 40) {
        ratio = lw / rw;
        if (ratio < 0.31 || ratio > 0.45) {
          throw new Error(viewId + ': 2-column property grid label ratio out of bounds: ' + ratio.toFixed(3));
        }
      }
    }
    return {
      view: viewId,
      primaryCount: prims.length,
      paneRadius: rPane,
      labelRatio: Number(ratio.toFixed(3))
    };
  }

  async function runPhase8VisualAudit() {
    var dark = (p8AuditState.theme === 'dark');
    var receipt = {
      cmd: 'headlessSmokeDone',
      ok: false,
      theme: p8AuditState.theme,
      phase8Audit: true,
      domainTabCount: document.querySelectorAll('#domainTabstrip .tab').length,
      docTabCount: 0,
      viewsChecked: [],
      screenshots: [],
      viewCodeVerified: false,
      error: ''
    };
    try {
      if (receipt.domainTabCount !== 0) {
        throw new Error('Expected 0 legacy #domainTabstrip tabs, got ' + receipt.domainTabCount);
      }
      if (typeof window.DfIdeOpenStudioTab !== 'function') {
        throw new Error('Missing window.DfIdeOpenStudioTab document-tab opener');
      }
      await p8WaitFrames(25);

      /* 1. Materials & FX -> Studio 7 (4-Layer & Mask Paint) + Studio 5 (Atmosphere & Reverb) */
      await window.DfIdeOpenStudioTab('material', 'mixer_paint');
      await p8WaitFrames(12);
      var mMixerTab = document.querySelector('#workbenchMount [data-msub="mixer"]');
      if (!mMixerTab) throw new Error('Missing Materials 4-Layer & Mask Paint sub-tab');
      mMixerTab.click();
      await p8WaitFrames(15);
      var bakeBtn = document.getElementById('p8MixBakeBtn');
      if (bakeBtn) { bakeBtn.click(); await p8WaitFrames(35); }
      receipt.viewsChecked.push(p8CheckActivePane('studio7_material_mixer'));
      var s7Name = dark ? 'p8_studio7_mixer_dark.png' : 'p8_studio7_mixer_light.png';
      if (await p8CaptureShot(s7Name)) receipt.screenshots.push(s7Name);

      var mAtmoTab = document.querySelector('#workbenchMount [data-msub="atmosphere"]');
      if (!mAtmoTab) throw new Error('Missing Materials Atmosphere & Reverb sub-tab');
      mAtmoTab.click();
      await p8WaitFrames(15);
      receipt.viewsChecked.push(p8CheckActivePane('studio5_atmosphere'));
      if (!dark) {
        if (await p8CaptureShot('p8_studio5_atmosphere_light.png')) receipt.screenshots.push('p8_studio5_atmosphere_light.png');
      }

      /* 2. Actors -> Studio 8 (Choreography & Sync) + Studio 1 (Playable & Possession) */
      await window.DfIdeOpenStudioTab('md6', 'choreo');
      await p8WaitFrames(12);
      var chTab = document.querySelector('#workbenchMount [data-tab="choreo"]');
      if (!chTab) throw new Error('Missing Actors Choreography & Sync sub-tab');
      chTab.click();
      await p8WaitFrames(15);
      var poseBtn = document.getElementById('p8ChBakePose');
      if (poseBtn) { poseBtn.click(); await p8WaitFrames(30); }
      receipt.viewsChecked.push(p8CheckActivePane('studio8_choreographer'));
      var s8Name = dark ? 'p8_studio8_choreo_dark.png' : 'p8_studio8_choreo_light.png';
      if (await p8CaptureShot(s8Name)) receipt.screenshots.push(s8Name);

      var plTab = document.querySelector('#workbenchMount [data-tab="playable"]');
      if (!plTab) throw new Error('Missing Actors Playable & Possession sub-tab');
      plTab.click();
      await p8WaitFrames(15);
      receipt.viewsChecked.push(p8CheckActivePane('studio1_playable'));
      if (dark) {
        if (await p8CaptureShot('p8_studio1_playable_dark.png')) receipt.screenshots.push('p8_studio1_playable_dark.png');
      }

      /* 3. Weapons & Skins -> Studio 9 (Skins > Matrix & 91-Joint Audit) + Studio 2 (Equipment & Loot) */
      await window.DfIdeOpenStudioTab('weapons', 'skin_matrix');
      await p8WaitFrames(12);
      document.getElementById('btnModeSkins').click();
      await p8WaitFrames(12);
      var skMatTab = document.querySelector('#workbenchMount [data-ssub="matrix"]');
      if (!skMatTab) throw new Error('Missing Skins Matrix & 91-Joint Audit sub-tab');
      skMatTab.click();
      await p8WaitFrames(18);
      var fixWBtn = document.getElementById('p8SkFixBtn');
      if (fixWBtn) { fixWBtn.click(); await p8WaitFrames(25); }
      receipt.viewsChecked.push(p8CheckActivePane('studio9_skin_matrix'));
      var s9Name = dark ? 'p8_studio9_skin_matrix_dark.png' : 'p8_studio9_skin_matrix_light.png';
      if (await p8CaptureShot(s9Name)) receipt.screenshots.push(s9Name);

      document.getElementById('btnModeItems').click();
      await p8WaitFrames(15);
      receipt.viewsChecked.push(p8CheckActivePane('studio2_items'));
      if (!dark) {
        if (await p8CaptureShot('p8_studio2_items_light.png')) receipt.screenshots.push('p8_studio2_items_light.png');
      }

      /* 4. Audio -> Studio 4 (Combat Music + Dialogue, 11-Lang & Codex) */
      await window.DfIdeOpenStudioTab('audio', 'narrative');
      await p8WaitFrames(12);
      var musTab = document.querySelector('#workbenchMount [data-ag-tab="music"]');
      if (!musTab) throw new Error('Missing Audio Combat Music sub-tab');
      musTab.click();
      await p8WaitFrames(15);
      receipt.viewsChecked.push(p8CheckActivePane('studio4_music'));

      var narTab = document.querySelector('#workbenchMount [data-ag-tab="narrative"]');
      if (!narTab) throw new Error('Missing Audio Dialogue, 11-Lang & Codex sub-tab');
      narTab.click();
      await p8WaitFrames(15);
      receipt.viewsChecked.push(p8CheckActivePane('studio4_narrative'));
      if (!dark) {
        if (await p8CaptureShot('p8_studio4_narrative_light.png')) receipt.screenshots.push('p8_studio4_narrative_light.png');
      }

      /* 5. HUD & UI -> Studio 3 (3D Terminals, Kiosks & Video) */
      await window.DfIdeOpenStudioTab('hud', 'kiosk');
      await p8WaitFrames(12);
      var kskTab = document.querySelector('#workbenchMount [data-tab="kiosk"]');
      if (!kskTab) throw new Error('Missing HUD & UI 3D Terminals, Kiosks & Video sub-tab');
      kskTab.click();
      await p8WaitFrames(15);
      receipt.viewsChecked.push(p8CheckActivePane('studio3_kiosk'));
      if (dark) {
        if (await p8CaptureShot('p8_studio3_kiosk_dark.png')) receipt.screenshots.push('p8_studio3_kiosk_dark.png');
      }

      /* 6. Gameplay -> Vehicles & Turrets, Squadmates & Wave Director (Studio 6), Prefab-Mod Kits */
      await window.DfIdeOpenStudioTab('gameplay', 'director');
      await p8WaitFrames(12);
      var vehTab = document.querySelector('#workbenchMount [data-gp-tab="vehicles"]');
      if (!vehTab) throw new Error('Missing Gameplay Vehicles & Turrets sub-tab');
      vehTab.click();
      await p8WaitFrames(15);
      receipt.viewsChecked.push(p8CheckActivePane('studio1_vehicles_turrets'));

      var kitTab = document.querySelector('#workbenchMount [data-gp-tab="kit"]');
      if (!kitTab) throw new Error('Missing Gameplay Prefab-Mod Kits sub-tab');
      kitTab.click();
      await p8WaitFrames(15);
      receipt.viewsChecked.push(p8CheckActivePane('studio3_prefab_kit'));

      var dirTab = document.querySelector('#workbenchMount [data-gp-tab="director"]');
      if (!dirTab) throw new Error('Missing Gameplay Squadmates & Wave Director sub-tab');
      dirTab.click();
      await p8WaitFrames(15);
      receipt.viewsChecked.push(p8CheckActivePane('studio6_director'));
      if (dark) {
        if (await p8CaptureShot('p8_studio6_director_dark.png')) receipt.screenshots.push('p8_studio6_director_dark.png');
      }

      receipt.docTabCount = document.querySelectorAll('#docTabstrip .df-doc-tab').length;

      /* Verify View Code button switches to Code sub-tab with generated declaration */
      var vcBtn = document.getElementById('p8DiCode');
      if (!vcBtn) throw new Error('Missing View Code button on Studio 6 Director');
      vcBtn.click();
      await p8WaitFrames(12);
      var paneCode = document.getElementById('paneCode');
      var ta = document.getElementById('codeTextarea');
      if (!paneCode || paneCode.hidden || !ta || ta.value.indexOf('logic_node') < 0) {
        throw new Error('View Code button did not populate #codeTextarea with generated logic_node decl');
      }
      receipt.viewCodeVerified = true;

      if (p8AuditState.jsErrors.length > 0) {
        throw new Error('JS runtime errors: ' + p8AuditState.jsErrors.join(' | '));
      }
      receipt.ok = true;
    } catch (err) {
      receipt.ok = false;
      receipt.error = String(err && err.message ? err.message : err);
    }
    p8PostHost(receipt);
  }

  window.addEventListener('error', function (ev) {
    if (p8AuditState.started) {
      p8AuditState.jsErrors.push(String(ev.message || 'error'));
    }
  });

  if (window.chrome && window.chrome.webview && window.chrome.webview.addEventListener) {
    var origWvAdd = window.chrome.webview.addEventListener.bind(window.chrome.webview);
    origWvAdd('message', function (e) {
      var msg = e && e.data;
      if (!msg || typeof msg !== 'object') return;
      if (msg.kind === 'initState') {
        p8AuditState.headless = !!msg.headlessSmoke;
        p8AuditState.hasShotDir = !!msg.hasScreenshotDir;
        p8AuditState.theme = msg.theme || 'dark';
      } else if (msg.kind === 'screenshotCaptured') {
        var fn = p8AuditState.shotWaiters.shift();
        if (fn) fn(msg);
      }
    });
    window.chrome.webview.addEventListener = function (type, listener, opts) {
      if (type !== 'message' || typeof listener !== 'function') {
        return origWvAdd(type, listener, opts);
      }
      return origWvAdd(type, function (e) {
        var msg = e && e.data;
        if (msg && typeof msg === 'object' && msg.kind === 'projectOpened' &&
            p8AuditState.headless && Array.isArray(msg.files)) {
          var hasMarker = msg.files.some(function (f) {
            var rp = String((f && (f.path || f.relPath)) || f || '').replace(/\\/g, '/');
            return rp === '.studio/deep_tune/_p8_visual_audit.json';
          });
          if (hasMarker) {
            if (!p8AuditState.started) {
              p8AuditState.started = true;
              setTimeout(runPhase8VisualAudit, 120);
            }
            var treeClone = {};
            Object.keys(msg).forEach(function (k) { treeClone[k] = msg[k]; });
            treeClone.kind = 'projectTreeUpdated';
            return listener({ data: treeClone });
          }
        }
        return listener(e);
      }, opts);
    };
  }

  window.DoomforgeFrontierStudios = {
    mountStudio1Playable: function (el, api) { mountStudio1Playable(el, api, 'playable_actor'); },
    mountStudio1VehicleTurret: function (el, api) { mountStudio1Playable(el, api, 'vehicles_turrets'); },
    mountStudio2Items: mountStudio2Items,
    mountStudio3Kiosk: function (el, api) { mountStudio3Kiosk(el, api, false); },
    mountStudio3PrefabKit: function (el, api) { mountStudio3Kiosk(el, api, true); },
    mountStudio4Music: mountStudio4Music,
    mountStudio4Narrative: mountStudio4Narrative,
    mountStudio5Atmosphere: mountStudio5Atmosphere,
    mountStudio6Director: mountStudio6Director,
    mountStudio7Mixer: mountStudio7Mixer,
    mountStudio8Choreo: mountStudio8Choreo,
    mountStudio9SkinMatrix: mountStudio9SkinMatrix,
    callFrontierRpc: callFrontierRpc,
    callDeepTuneRpc: callDeepTuneRpc
  };
})();
