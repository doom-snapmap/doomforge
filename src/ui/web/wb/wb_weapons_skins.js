/* wb_weapons_skins.js -- Phase 7 Visual Weapon Feel, Spread & Recoil Studio +
 * Iron-Sight / Equip Readiness Solver & 91-Bone Co-op Player Skins Workbench.
 * Pure 7-bit ASCII. Styled strictly with studio.css tokens (zero hardcoded hex colors).
 */
(function () {
  'use strict';
  window.DfWorkbenches = window.DfWorkbenches || {};

  var COOP_AMMO_POOLS = [
    'ammo/player/coop/loadout/heavy_assault_rifle_mp_base',
    'ammo/player/coop/loadout/pistol_mp_base',
    'ammo/player/coop/loadout/combat_shotgun_mp_base',
    'ammo/player/coop/loadout/super_shotgun_mp_base',
    'ammo/player/coop/loadout/plasma_rifle_mp_base',
    'ammo/player/coop/loadout/chaingun_mp_base',
    'ammo/player/coop/loadout/gauss_rifle_mp_base',
    'ammo/player/coop/loadout/rocket_launcher_mp_base',
    'ammo/player/coop/loadout/bfg_mp_base'
  ];

  var STYLE_ID = 'dfWbWeaponsSkinsStyles';

  function ensureStyles() {
    if (document.getElementById(STYLE_ID)) return;
    var st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = [
      '.df-wbwpn-grid { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:8px 10px; }',
      '.df-wbwpn-field { display:flex; flex-direction:column; gap:3px; min-width:0; }',
      '.df-wbwpn-field label { color:var(--muted); font-size:11px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }',
      '.df-wbwpn-field input, .df-wbwpn-field select { width:100%; height:25px; min-width:0; }',
      '.df-wbwpn-vec3 { display:grid; grid-template-columns:1fr 1fr 1fr; gap:5px; }',
      '.df-wbwpn-readout { font-family:Consolas, "Courier New", monospace; font-size:10.5px; padding:6px 8px; border-left:2px solid var(--border2); background:var(--panel2); color:var(--text); white-space:pre-wrap; line-height:1.4; }',
      '.df-wbwpn-timeline { display:flex; align-items:flex-end; gap:2px; height:44px; padding:4px; background:var(--field); border:1px solid var(--border); border-radius:4px; overflow-x:auto; }',
      '.df-wbwpn-fbar { flex:1 1 6px; min-width:5px; border-radius:2px 2px 0 0; background:var(--accent); }',
      '.df-wbwpn-fbar.floor { background:var(--dangerText); }',
      '.df-wbwpn-fbar.warn { background:var(--warnText); }',
      '.df-wbwpn-fbar.ready { background:var(--ok); }',
      '.df-wbwpn-table-wrap { max-height:190px; overflow-y:auto; border-top:1px solid var(--border); border-bottom:1px solid var(--border); }',
      '.wbw-ballistic-svg { width:100%; height:158px; display:block; }'
    ].join('\n');
    document.head.appendChild(st);
  }

  function esc(s) {
    return String(s === undefined || s === null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function iconUse(name, toneCls) {
    return '<svg class="ui-icon' + (toneCls ? ' ' + toneCls : '') + '" aria-hidden="true"><use href="#icon-' + name + '"></use></svg>';
  }

  function fmtNum(n, digits) {
    var v = Number(n);
    if (!isFinite(v)) return '0';
    return v.toFixed(digits === undefined ? 4 : digits);
  }

  function fmtVec(arr, digits) {
    if (!Array.isArray(arr)) return '(0, 0, 0)';
    var d = digits === undefined ? 3 : digits;
    return '(' + arr.map(function (x) { return fmtNum(x, d); }).join(', ') + ')';
  }

  function applyWeaponTemplate(r, tplId) {
    if (tplId === 'tactical_scatter_shotgun') {
      r.label = 'Tactical Scatter Shotgun';
      r.slot = 'shotgun';
      r.hold_pose = 'shotgun';
      r.ammo = 'ammo/player/coop/loadout/combat_shotgun_mp_base';
      r.fire_mode = 'scatter_pump';
      r.fire_interval = 0.68;
      r.pellet_count = 12;
      r.spread_deg = 5.4;
      r.bloom_deg = 0.8;
      r.recoil_pitch = 2.6;
      r.recoil_yaw = 0.7;
      r.recoil_recovery = 0.55;
      r.clip = 8;
      r.starting_ammo = 32;
      r.max_ammo = 60;
    } else if (tplId === 'arc_rail_cannon') {
      r.label = 'Arc Rail Cannon';
      r.slot = 'gauss';
      r.hold_pose = 'heavy';
      r.ammo = 'ammo/player/coop/loadout/gauss_rifle_mp_base';
      r.fire_mode = 'charge_release';
      r.fire_interval = 1.15;
      r.pellet_count = 1;
      r.spread_deg = 0.15;
      r.bloom_deg = 0.05;
      r.recoil_pitch = 4.2;
      r.recoil_yaw = 0.2;
      r.recoil_recovery = 0.72;
      r.clip = 10;
      r.starting_ammo = 40;
      r.max_ammo = 100;
    } else if (tplId === 'melee_crucible') {
      r.label = 'Sentinel Energy Blade';
      r.slot = 'bfg';
      r.hold_pose = 'rifle';
      r.ammo = 'ammo/player/coop/loadout/bfg_mp_base';
      r.fire_mode = 'semi_auto';
      r.fire_interval = 0.45;
      r.pellet_count = 3;
      r.spread_deg = 8.0;
      r.bloom_deg = 0.0;
      r.recoil_pitch = 1.1;
      r.recoil_yaw = 1.4;
      r.recoil_recovery = 0.8;
      r.clip = 5;
      r.starting_ammo = 15;
      r.max_ammo = 30;
    } else {
      r.label = 'Plasma Burst Rifle';
      r.slot = 'plasma';
      r.hold_pose = 'rifle';
      r.ammo = 'ammo/player/coop/loadout/plasma_rifle_mp_base';
      r.fire_mode = 'burst_3';
      r.fire_interval = 0.11;
      r.pellet_count = 1;
      r.spread_deg = 1.35;
      r.bloom_deg = 0.28;
      r.recoil_pitch = 0.85;
      r.recoil_yaw = 0.34;
      r.recoil_recovery = 0.38;
      r.clip = 36;
      r.starting_ammo = 144;
      r.max_ammo = 300;
    }
  }

  function mountWorkbench(el, api) {
    if (!el) return;
    ensureStyles();

    var iv = (api && api.initialView) ? String(api.initialView) : '';
    var startMode = 'weapons';
    var startSkinTab = 'remap';
    if (iv === 'items' || iv === 'equipment' || iv === 'powerup' || iv === 'loot') startMode = 'items';
    else if (iv === 'skin_matrix' || iv === 'matrix') { startMode = 'skins'; startSkinTab = 'matrix'; }
    else if (iv === 'skins') startMode = 'skins';

    var openRel = (api && typeof api.getOpenFile === 'function') ? String(api.getOpenFile() || '') : '';
    var openStem = openRel ? openRel.slice(openRel.lastIndexOf('/') + 1).replace(/\.[a-z0-9.]+$/i, '') : '';
    var openFields = (api && typeof api.getCstFields === 'function') ? (api.getCstFields() || []) : [];
    function openFieldVal(k, fb) {
      for (var fi = 0; fi < openFields.length; fi++) {
        if (String(openFields[fi].key || '').toLowerCase() === k.toLowerCase()) {
          return String(openFields[fi].value || '').replace(/^"|"$/g, '');
        }
      }
      return fb;
    }
    var openType = openFieldVal('type', '');
    var isOpenSkin = (openType === 'player_skin' || /skin/i.test(openRel));
    if (!iv && isOpenSkin) startMode = 'skins';

    var state = {
      mode: startMode,
      wpnTab: (iv === 'rig') ? 'rig' : 'feel',
      skinTab: startSkinTab,
      templateId: 'plasma_burst_rifle',
      rangeMeters: 10,
      weaponsList: [],
      currentWeapon: (!isOpenSkin && openStem) ? openStem : '',
      weaponRecipe: {
        name: (!isOpenSkin && openStem) ? openStem : '',
        label: (!isOpenSkin && openStem) ? openFieldVal('name', '') : '',
        slot: openFieldVal('slot', 'rifle'),
        hold_pose: 'rifle',
        weapon_anim_set: 'WEAPONANIM_RIFLE',
        fp_hands_model: openFieldVal('handsModelMD6', ''),
        fp_hands_attach: 'righthandattach',
        ammo: openFieldVal('ammo', 'ammo/player/coop/loadout/heavy_assault_rifle_mp_base'),
        fire_mode: 'full_auto',
        pellet_count: parseInt(openFieldVal('pelletCount', '1'), 10) || 1,
        spread_deg: parseFloat(openFieldVal('spreadDeg', '1.6')) || 1.6,
        bloom_deg: 0.32,
        recoil_pitch: 0.95,
        recoil_yaw: 0.38,
        recoil_recovery: 0.40,
        clip: parseInt(openFieldVal('clipSize', '30'), 10) || 30,
        starting_ammo: 120,
        max_ammo: 300,
        fire_interval: parseFloat(openFieldVal('fireRate', '0.12')) || 0.12,
        eye_relief_x: 12.0,
        sight_tag: 'tag_sight',
        muzzle_joint: 'tag_flash',
        skl_path: '',
        ads_anim: '',
        bringup_anim: '',
        max_pitch_deg: 10.0,
        aim_ready_frame: 0,
        aim_ready_ms: 0.0,
        ads_offset_xyz: [0, 0, 0],
        ads_angles_pyr: [0, 0, 0],
        ads_quat: [0, 0, 0, 1],
        ads_residual: 0.0,
        toybox: true
      },
      adsResult: null,
      pitchResult: null,

      skinsList: [],
      currentSkin: (isOpenSkin && openStem) ? openStem : '',
      skinRecipe: {
        name: (isOpenSkin && openStem) ? openStem : '',
        label: (isOpenSkin && openStem) ? openFieldVal('name', '') : '',
        description: '',
        skl_path: '',
        first_person: openFieldVal('fp_hands', ''),
        third_person: openFieldVal('tp_body', ''),
        fallback: 'default',
        joint_overrides: {}
      },
      skinInspect: null,
      boneFilter: '',
      status: 'Tune spread cone, 30-shot recoil climb, and cheatkeep-safe co-op ammo pools.'
    };

    var rpcQueue = Promise.resolve();
    function rpc(wbId, action, params) {
      var run = function () {
        if (!api || typeof api.callWorkbench !== 'function' || !api.getModDir || !api.getModDir()) {
          return Promise.resolve({ ok: false, error: 'Workbench API unavailable' });
        }
        return api.callWorkbench(wbId, action, params || {}).catch(function (e) {
          return { ok: false, error: String(e && e.message ? e.message : e) };
        });
      };
      var next = rpcQueue.then(run, run);
      rpcQueue = next.then(function () {}, function () {});
      return next;
    }

    function toast(msg, tone) {
      if (api && typeof api.toast === 'function') api.toast(msg, tone || 'info');
    }

    function ensureBallisticDefaults(r) {
      if (!r.fire_mode) r.fire_mode = 'full_auto';
      if (r.pellet_count == null) r.pellet_count = (r.slot === 'shotgun' || r.slot === 'double_barrel') ? 10 : 1;
      if (r.spread_deg == null) r.spread_deg = r.pellet_count > 1 ? 5.2 : 1.6;
      if (r.bloom_deg == null) r.bloom_deg = 0.32;
      if (r.recoil_pitch == null) r.recoil_pitch = 0.95;
      if (r.recoil_yaw == null) r.recoil_yaw = 0.38;
      if (r.recoil_recovery == null) r.recoil_recovery = 0.40;
    }

    function computeSpreadAndRecoilSamples() {
      var r = state.weaponRecipe;
      ensureBallisticDefaults(r);
      var distU = state.rangeMeters * 52.4934;
      var pellets = Math.max(1, Math.min(24, Math.round(r.pellet_count || 1)));
      var samplesCount = pellets > 1 ? pellets * 2 : 16;
      var spreadPts = [];
      for (var i = 0; i < samplesCount; i++) {
        var shotIdx = pellets > 1 ? Math.floor(i / pellets) : i;
        var effDeg = (Number(r.spread_deg) || 0) + Math.min(6.0, shotIdx * (Number(r.bloom_deg) || 0) * 0.35);
        var radMax = distU * Math.tan(effDeg * Math.PI / 180);
        var golden = i * 2.39996323;
        var rr = radMax * Math.sqrt((i + 0.5) / samplesCount);
        spreadPts.push([Number((Math.cos(golden) * rr).toFixed(2)), Number((Math.sin(golden) * rr).toFixed(2))]);
      }

      var recoilPts = [];
      var pitch = 0;
      var yaw = 0;
      var kp = Number(r.recoil_pitch) || 0.8;
      var ky = Number(r.recoil_yaw) || 0.3;
      var recov = Math.max(0.05, Math.min(0.95, Number(r.recoil_recovery) || 0.4));
      for (var s = 1; s <= 30; s++) {
        pitch = pitch * (1 - recov * 0.38) + kp * (1 + Math.min(0.8, s * 0.025));
        yaw = yaw * 0.82 + Math.sin(s * 1.35) * ky;
        recoilPts.push({ shot: s, pitch: Number(pitch.toFixed(2)), yaw: Number(yaw.toFixed(2)) });
      }
      return {
        ok: true,
        weapon: r.name,
        range_m: state.rangeMeters,
        spread_radius_u: distU * Math.tan((Number(r.spread_deg) || 0) * Math.PI / 180),
        spread: spreadPts,
        recoil: recoilPts
      };
    }

    var showSpreadPreview = false;

    function pushWeaponOverlay() {
      var preview = computeSpreadAndRecoilSamples();
      if (!showSpreadPreview) return preview;
      var vp = window.DoomforgeViewport;
      if (vp && typeof vp.setComposerOverlay === 'function') {
        vp.setComposerOverlay('weapon', preview);
      }
      if (api && api.post) {
        api.post({
          cmd: 'composerPreview',
          domain: 'weapon',
          docJson: JSON.stringify(state.weaponRecipe)
        });
      }
      return preview;
    }

    function generateWeaponDecl() {
      var r = state.weaponRecipe;
      ensureBallisticDefaults(r);
      return [
        '// Doomforge Phase 7 Weapon Feel & Co-op Ammo Declaration (entities/' + r.name + '.decl)',
        '{',
        '    type "weapon"',
        '    name "' + (r.label || r.name) + '"',
        '    slot "' + (r.slot || 'rifle') + '"',
        '    holdPose "' + (r.hold_pose || 'rifle') + '"',
        '    toybox ' + (r.toybox !== false ? 'yes' : 'no'),
        '    fireMode "' + r.fire_mode + '"',
        '    fireInterval ' + Number(r.fire_interval || 0.12).toFixed(3),
        '    pelletCount ' + Math.round(r.pellet_count || 1),
        '    baseSpreadDeg ' + Number(r.spread_deg || 1.5).toFixed(2),
        '    bloomPerShotDeg ' + Number(r.bloom_deg || 0.3).toFixed(2),
        '    recoilKick { pitch ' + Number(r.recoil_pitch || 0.9).toFixed(2) + ' yaw ' + Number(r.recoil_yaw || 0.3).toFixed(2) + ' recovery ' + Number(r.recoil_recovery || 0.4).toFixed(2) + ' }',
        '    coopAmmo {',
        '        ammoDecl "' + (r.ammo || COOP_AMMO_POOLS[0]) + '"',
        '        clipSize ' + Math.round(r.clip || 30),
        '        startingAmmo ' + Math.round(r.starting_ammo || 120),
        '        maxReserve ' + Math.min(300, Math.round(r.max_ammo || 300)),
        '    }',
        '}',
        ''
      ].join('\n');
    }

    function generateSkinDecl() {
      var s = state.skinRecipe;
      return [
        '// Doomforge Co-op Player Skin Declaration (player/skins/' + s.name + '.decl)',
        '{',
        '    type "skin"',
        '    name "' + (s.label || s.name) + '"',
        '    fallback "' + (s.fallback || 'default') + '"',
        '    skeleton "' + (s.skl_path || 'meshes/skins/custom.bmd6skl') + '"',
        '}',
        ''
      ].join('\n');
    }

    function renderSpreadSvg(preview) {
      var vw = 216, vh = 158;
      var cx = vw * 0.5, cy = vh * 0.52;
      var scale = 1.05;
      var parts = [];
      /* Slayer 56x92u silhouette reference at target range */
      var sw = 56 * scale, sh = 92 * scale;
      parts.push('<rect x="' + (cx - sw * 0.5).toFixed(1) + '" y="' + (cy - sh * 0.5).toFixed(1) + '" width="' + sw.toFixed(1) + '" height="' + sh.toFixed(1) + '" rx="4" fill="color-mix(in srgb, var(--panel2) 70%, transparent)" stroke="var(--border2)" stroke-width="1" stroke-dasharray="3 3" />');
      [24, 48, 72].forEach(function (rad) {
        parts.push('<circle cx="' + cx + '" cy="' + cy + '" r="' + rad + '" fill="none" stroke="color-mix(in srgb, var(--border2) 65%, transparent)" stroke-width="0.9" />');
      });
      parts.push('<line x1="' + (cx - 78) + '" y1="' + cy + '" x2="' + (cx + 78) + '" y2="' + cy + '" stroke="var(--border)" stroke-width="0.8" />');
      parts.push('<line x1="' + cx + '" y1="' + (cy - 72) + '" x2="' + cx + '" y2="' + (cy + 72) + '" stroke="var(--border)" stroke-width="0.8" />');

      var coneR = Math.min(72, Math.max(3, (preview.spread_radius_u || 12) * scale));
      parts.push('<circle cx="' + cx + '" cy="' + cy + '" r="' + coneR.toFixed(1) + '" fill="color-mix(in srgb, var(--accent) 12%, transparent)" stroke="var(--accent)" stroke-width="1.4" />');

      (preview.spread || []).forEach(function (pt, idx) {
        var px = Math.max(10, Math.min(vw - 10, cx + pt[0] * scale));
        var py = Math.max(10, Math.min(vh - 10, cy + pt[1] * scale));
        parts.push('<circle cx="' + px.toFixed(1) + '" cy="' + py.toFixed(1) + '" r="2.4" fill="' + (idx === 0 ? 'var(--ok)' : 'var(--asset-rust)') + '" />');
      });
      return '<svg class="wbw-ballistic-svg" id="wbwSpreadSvg" viewBox="0 0 ' + vw + ' ' + vh + '">' + parts.join('') + '</svg>';
    }

    function renderRecoilSvg(preview) {
      var vw = 216, vh = 158;
      var padL = 24, padR = 12, padT = 12, padB = 18;
      var pw = vw - padL - padR, ph = vh - padT - padB;
      var samples = preview.recoil || [];
      var maxP = 10;
      samples.forEach(function (s) { if (s.pitch > maxP) maxP = s.pitch; });

      var parts = [];
      parts.push('<line x1="' + padL + '" y1="' + (vh - padB) + '" x2="' + (vw - padR) + '" y2="' + (vh - padB) + '" stroke="var(--border2)" stroke-width="1" />');
      parts.push('<line x1="' + padL + '" y1="' + padT + '" x2="' + padL + '" y2="' + (vh - padB) + '" stroke="var(--border2)" stroke-width="1" />');

      if (samples.length) {
        var pathD = samples.map(function (s, idx) {
          var x = padL + ((s.shot - 1) / 29) * pw;
          var y = (vh - padB) - (s.pitch / maxP) * ph;
          return (idx === 0 ? 'M ' : 'L ') + x.toFixed(1) + ' ' + y.toFixed(1);
        }).join(' ');
        parts.push('<path d="' + pathD + '" fill="none" stroke="var(--accent)" stroke-width="2" />');

        samples.forEach(function (s) {
          if (s.shot === 1 || s.shot === 3 || s.shot % 5 === 0) {
            var x = padL + ((s.shot - 1) / 29) * pw;
            var y = (vh - padB) - (s.pitch / maxP) * ph;
            parts.push('<circle cx="' + x.toFixed(1) + '" cy="' + y.toFixed(1) + '" r="2.3" fill="var(--asset-gold)" />');
          }
        });
      }
      parts.push('<text x="' + (padL + 4) + '" y="' + (padT + 9) + '" fill="var(--muted)" font-size="9" font-family="Consolas, monospace">Peak +' + maxP.toFixed(1) + ' deg (30 shots)</text>');
      parts.push('<text x="' + (vw - padR) + '" y="' + (vh - 5) + '" fill="var(--muted)" font-size="9" font-family="Consolas, monospace" text-anchor="end">Shot 1..30</text>');
      return '<svg class="wbw-ballistic-svg" id="wbwRecoilSvg" viewBox="0 0 ' + vw + ' ' + vh + '">' + parts.join('') + '</svg>';
    }

    function collectWeaponForm() {
      var r = state.weaponRecipe;
      ensureBallisticDefaults(r);
      var gv = function (id, defVal) {
        var n = el.querySelector('#' + id);
        return n ? n.value : defVal;
      };
      r.name = String(gv('wbwSlug', r.name)).trim() || 'custom_rifle';
      state.currentWeapon = r.name;
      r.label = gv('wbwLabel', r.label);
      r.slot = gv('wbwSlot', r.slot);
      r.hold_pose = gv('wbwHoldPose', r.hold_pose);
      r.fp_hands_attach = gv('wbwFpAttach', r.fp_hands_attach);
      r.fire_mode = gv('wbwFireMode', r.fire_mode);
      r.pellet_count = Math.max(1, Math.min(24, parseInt(gv('wbwPellets', r.pellet_count), 10) || 1));
      r.spread_deg = Math.max(0, parseFloat(gv('wbwSpread', r.spread_deg)) || 0);
      r.bloom_deg = Math.max(0, parseFloat(gv('wbwBloom', r.bloom_deg)) || 0);
      r.recoil_pitch = Math.max(0, parseFloat(gv('wbwRecPitch', r.recoil_pitch)) || 0);
      r.recoil_yaw = Math.max(0, parseFloat(gv('wbwRecYaw', r.recoil_yaw)) || 0);
      r.recoil_recovery = Math.max(0.05, Math.min(0.95, parseFloat(gv('wbwRecRecov', r.recoil_recovery)) || 0.4));
      r.ammo = String(gv('wbwAmmo', r.ammo)).trim() || COOP_AMMO_POOLS[0];
      r.initial_ammo_decl = r.ammo;
      r.clip = Math.max(1, parseInt(gv('wbwClip', r.clip), 10) || 30);
      r.starting_ammo = Math.max(0, parseInt(gv('wbwStartAmmo', r.starting_ammo), 10) || 90);
      r.max_ammo = Math.min(300, Math.max(r.clip, parseInt(gv('wbwMaxAmmo', r.max_ammo), 10) || 300));
      r.fire_interval = Math.max(0.02, parseFloat(gv('wbwFireInt', r.fire_interval)) || 0.12);
      r.skl_path = String(gv('wbwSklPath', r.skl_path)).trim();
      r.ads_anim = String(gv('wbwAdsAnim', r.ads_anim)).trim();
      r.sight_tag = String(gv('wbwSightTag', r.sight_tag)).trim() || 'tag_sight';
      r.eye_relief_x = parseFloat(gv('wbwEyeRelief', r.eye_relief_x));
      if (!isFinite(r.eye_relief_x)) r.eye_relief_x = 12.0;
      r.bringup_anim = String(gv('wbwBringupAnim', r.bringup_anim)).trim();
      r.muzzle_joint = String(gv('wbwMuzzleTag', r.muzzle_joint)).trim() || 'tag_flash';
      r.max_pitch_deg = Math.max(0.5, parseFloat(gv('wbwMaxPitch', r.max_pitch_deg)) || 10.0);
      var tb = el.querySelector('#wbwToybox');
      if (tb) r.toybox = !!tb.checked;
      return r;
    }

    function collectSkinForm() {
      var r = state.skinRecipe;
      var gv = function (id, defVal) {
        var n = el.querySelector('#' + id);
        return n ? n.value : defVal;
      };
      r.name = String(gv('wbwSlug', r.name)).trim() || 'uac_striker_custom';
      state.currentSkin = r.name;
      r.label = gv('wbsLabel', r.label);
      r.description = gv('wbsDesc', r.description);
      r.skl_path = String(gv('wbsSklPath', r.skl_path)).trim();
      r.first_person = String(gv('wbsFpPath', r.first_person)).trim();
      r.third_person = String(gv('wbsTpPath', r.third_person)).trim();
      r.fallback = gv('wbsFallback', r.fallback);
      return r;
    }

    async function loadWeaponData(slug) {
      var target = slug || state.currentWeapon || '';
      if (api && api.post) api.post({ cmd: 'composerList', domain: 'weapon' });
      var listResp = await rpc('weapons', 'list_weapons', {});
      if (listResp && listResp.ok && listResp.data && Array.isArray(listResp.data.weapons)) {
        state.weaponsList = listResp.data.weapons;
        if (!slug && !target && state.weaponsList.length > 0) {
          target = state.weaponsList[0].name || '';
        }
      }
      if (target) {
        var insp = await rpc('weapons', 'inspect_weapon', { name: target });
        if (insp && insp.ok && insp.data && insp.data.recipe) {
          state.currentWeapon = insp.data.name || target;
          state.weaponRecipe = Object.assign(state.weaponRecipe, insp.data.recipe);
          ensureBallisticDefaults(state.weaponRecipe);
        }
      }
      if (state.mode === 'weapons') render();
    }

    async function loadSkinData(slug) {
      var target = slug || state.currentSkin || '';
      var listResp = await rpc('skins', 'list_skins', {});
      if (listResp && listResp.ok && listResp.data && Array.isArray(listResp.data.skins)) {
        state.skinsList = listResp.data.skins;
        if (!slug && !target && state.skinsList.length > 0) {
          target = state.skinsList[0].name || '';
        }
      }
      if (target) {
        var insp = await rpc('skins', 'inspect_skin', { name: target });
        if (insp && insp.ok && insp.data) {
          state.currentSkin = insp.data.name || target;
          state.skinInspect = insp.data;
          if (insp.data.recipe) state.skinRecipe = insp.data.recipe;
        }
      }
      if (state.mode === 'skins') render();
    }

    function renderTimelineBars(frames, aimReadyFrame, maxPitch) {
      if (!Array.isArray(frames) || frames.length === 0) return '';
      var bars = frames.map(function (f) {
        var p = Number(f.pitch_deg) || 0;
        var mag = Math.min(90, Math.max(4, Math.abs(p)));
        var hPct = Math.round(14 + (mag / 90) * 84);
        var cls = 'df-wbwpn-fbar';
        if (f.floor_pointing || p < -35) cls += ' floor';
        else if (Math.abs(p) > maxPitch || f.frame < aimReadyFrame) cls += ' warn';
        else cls += ' ready';
        return '<div class="' + cls + '" style="height:' + hPct + '%" title="Frame ' + f.frame + ': ' + fmtNum(p, 1) + ' deg"></div>';
      }).join('');
      return '<div class="df-wbwpn-timeline">' + bars + '</div>';
    }

    function renderWeaponFeelSubView() {
      var r = state.weaponRecipe;
      ensureBallisticDefaults(r);
      var preview = pushWeaponOverlay();
      var rpm = Math.round(60 / Math.max(0.02, Number(r.fire_interval) || 0.12));
      var ammoSafe = /^ammo\/player\/coop\/loadout\/[a-z0-9_]+_mp_base$/i.test(String(r.ammo || '').trim());

      return [
        /* Dual Ballistic Spread & Recoil Visualizer */
        '<div class="p7-dual-stage">',
        '  <div class="p7-dual-pane">',
        '    <div class="p7-dual-cap">',
        '      <span>Spread Pattern (56x92u ref)</span>',
        '      <div class="ti-segmented" style="padding:0;">',
        '        <button type="button" class="ti-seg-btn' + (state.rangeMeters === 10 ? ' active' : '') + '" data-range-m="10" style="height:17px;padding:0 5px;font-size:9.5px;">10m</button>',
        '        <button type="button" class="ti-seg-btn' + (state.rangeMeters === 25 ? ' active' : '') + '" data-range-m="25" style="height:17px;padding:0 5px;font-size:9.5px;">25m</button>',
        '      </div>',
        '    </div>',
        '    <div id="wbwSpreadWrap">' + renderSpreadSvg(preview) + '</div>',
        '  </div>',
        '  <div class="p7-dual-pane">',
        '    <div class="p7-dual-cap"><span>30-Shot Recoil Kick Curve</span><span>' + rpm + ' RPM</span></div>',
        '    <div id="wbwRecoilWrap">' + renderRecoilSvg(preview) + '</div>',
        '  </div>',
        '</div>',

        /* Two-Column Weapon Feel & cheatkeep-Safe Co-op Ammo Composer */
        '<div class="p7-pg">',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Display Name &amp; Slot</div>',
        '    <div class="p7-pg-ctl">',
        '      <input type="text" id="wbwLabel" value="' + esc(r.label || '') + '">',
        '      <select id="wbwSlot" style="max-width:106px;">' +
                 ['rifle', 'pistol', 'shotgun', 'double_barrel', 'plasma', 'chaingun', 'rocket', 'gauss', 'bfg'].map(function (s) {
                   return '<option value="' + s + '"' + ((r.slot || 'rifle') === s ? ' selected' : '') + '>' + s + '</option>';
                 }).join('') +
        '      </select>',
        '    </div>',
        '  </div>',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Fire Mode &amp; Interval</div>',
        '    <div class="p7-pg-ctl">',
        '      <select id="wbwFireMode">' +
                 [['full_auto', 'Full-Auto'], ['burst_3', '3-Round Burst'], ['semi_auto', 'Semi-Auto'], ['scatter_pump', 'Scatter / Pump'], ['charge_release', 'Charge & Release']].map(function (fm) {
                   return '<option value="' + fm[0] + '"' + (r.fire_mode === fm[0] ? ' selected' : '') + '>' + fm[1] + '</option>';
                 }).join('') +
        '      </select>',
        '      <input type="number" class="mono" id="wbwFireInt" step="0.01" min="0.02" value="' + esc(r.fire_interval || 0.12) + '" style="max-width:68px;" title="Fire interval (s)">',
        '      <span class="p7-unit">s</span>',
        '    </div>',
        '  </div>',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Pellets &amp; Spread (deg)</div>',
        '    <div class="p7-pg-ctl">',
        '      <input type="number" class="mono" id="wbwPellets" min="1" max="24" value="' + Math.round(r.pellet_count || 1) + '" style="max-width:52px;" title="Pellets per shot">',
        '      <input type="range" id="wbwSpread" min="0" max="12" step="0.1" value="' + Number(r.spread_deg || 1.6) + '">',
        '      <span class="p7-unit" id="wbwSpreadLbl">' + Number(r.spread_deg || 1.6).toFixed(1) + ' deg</span>',
        '    </div>',
        '  </div>',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Bloom &amp; Recoil Kick</div>',
        '    <div class="p7-pg-ctl">',
        '      <input type="number" class="mono" id="wbwBloom" step="0.05" min="0" value="' + Number(r.bloom_deg || 0.3).toFixed(2) + '" title="Bloom per shot (deg)">',
        '      <input type="number" class="mono" id="wbwRecPitch" step="0.1" min="0" value="' + Number(r.recoil_pitch || 0.9).toFixed(2) + '" title="Vertical recoil kick (deg)">',
        '      <input type="number" class="mono" id="wbwRecYaw" step="0.05" min="0" value="' + Number(r.recoil_yaw || 0.35).toFixed(2) + '" title="Horizontal drift (deg)">',
        '      <input type="number" class="mono" id="wbwRecRecov" step="0.05" min="0.05" max="0.95" value="' + Number(r.recoil_recovery || 0.4).toFixed(2) + '" title="Recovery damping">',
        '    </div>',
        '  </div>',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Co-op Ammo (cheatkeep)</div>',
        '    <div class="p7-pg-ctl">',
        '      <input type="text" id="wbwAmmo" class="mono" list="wbwAmmoPools" value="' + esc(r.ammo || COOP_AMMO_POOLS[0]) + '">',
        '      <datalist id="wbwAmmoPools">' + COOP_AMMO_POOLS.map(function (ap) { return '<option value="' + ap + '"></option>'; }).join('') + '</datalist>',
        '      <span class="p7-unit" style="color:' + (ammoSafe ? 'var(--muted)' : 'var(--warnText)') + ';">' + (ammoSafe ? 'cheatkeep safe' : 'non-mp_base') + '</span>',
        '    </div>',
        '  </div>',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Mag / Start / Reserve</div>',
        '    <div class="p7-pg-ctl">',
        '      <div class="p7-vec3">',
        '        <input type="number" class="mono" min="1" max="999" id="wbwClip" value="' + esc(r.clip || 30) + '">',
        '        <input type="number" class="mono" min="0" max="300" id="wbwStartAmmo" value="' + esc(r.starting_ammo !== undefined ? r.starting_ammo : 120) + '">',
        '        <input type="number" class="mono" min="1" max="300" id="wbwMaxAmmo" value="' + esc(r.max_ammo || 300) + '">',
        '      </div>',
        '      <label class="df-check" title="Show in SnapMap Toybox"><input type="checkbox" id="wbwToybox"' + (r.toybox !== false ? ' checked' : '') + '><span>Toybox</span></label>',
        '    </div>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function renderWeaponRigSubView() {
      var r = state.weaponRecipe;
      var sx = Array.isArray(r.sight_pos) ? r.sight_pos : [0, 0, 0];
      var adsOff = state.adsResult ? state.adsResult.ads_offset_xyz : r.ads_offset_xyz;
      var adsPyr = state.adsResult ? state.adsResult.ads_angles_pyr : r.ads_angles_pyr;
      var adsRes = state.adsResult ? state.adsResult.residual : (r.ads_residual || 0);
      var pr = state.pitchResult;
      var readyFrame = pr ? pr.aim_ready_frame : (r.aim_ready_frame || 0);
      var readyMs = pr ? pr.aim_ready_ms : (r.aim_ready_ms || 0);

      return [
        '<div class="p7-pad-body">',
        '<div class="st-section">',
        '  <div class="st-section-head"><h3 class="st-section-title">3rd-Person Co-op Hold Pose &amp; 1st-Person Hands</h3><button type="button" class="btn st-btn small" id="btnWbwSave">Save Recipe</button></div>',
        '  <div class="df-wbwpn-grid">',
        '    <div class="df-wbwpn-field"><label for="wbwHoldPose">3rd-Person Co-op Hold Pose</label><select id="wbwHoldPose">' +
               ['rifle', 'pistol', 'shotgun', 'heavy', 'chaingun', 'launcher'].map(function (p) {
                 return '<option value="' + p + '"' + ((r.hold_pose || 'rifle') === p ? ' selected' : '') + '>' + p + '</option>';
               }).join('') + '</select></div>',
        '    <div class="df-wbwpn-field"><label for="wbwFpAttach">1st-Person Hand Bone</label><input type="text" id="wbwFpAttach" class="mono" value="' + esc(r.fp_hands_attach || 'righthandattach') + '"></div>',
        '  </div>',
        '</div>',
        '<div class="st-section">',
        '  <div class="st-section-head"><h3 class="st-section-title">Iron-Sight Alignment &amp; Equip Readiness</h3><button type="button" class="btn st-btn small" id="btnWbwSolveAds">Align Sights</button></div>',
        '  <div class="df-wbwpn-grid">',
        '    <div class="df-wbwpn-field"><label for="wbwSklPath">Weapon Skeleton</label><input type="text" id="wbwSklPath" class="mono" value="' + esc(r.skl_path || '') + '" placeholder="meshes/weapon.bmd6skl"></div>',
        '    <div class="df-wbwpn-field"><label for="wbwAdsAnim">Aim Pose Clip</label><input type="text" id="wbwAdsAnim" class="mono" value="' + esc(r.ads_anim || '') + '" placeholder="animations/weapon_ads.bmd6anim"></div>',
        '    <div class="df-wbwpn-field"><label for="wbwSightTag">Sight Socket &amp; Eye Relief</label><div style="display:grid;grid-template-columns:1.3fr 0.7fr;gap:4px;"><input type="text" id="wbwSightTag" class="mono" value="' + esc(r.sight_tag || 'tag_sight') + '"><input type="number" step="0.5" id="wbwEyeRelief" value="' + esc(r.eye_relief_x !== undefined ? r.eye_relief_x : 12.0) + '"></div></div>',
        '    <div class="df-wbwpn-field"><label>Sight Offset (X, Y, Z)</label><div class="df-wbwpn-vec3"><input type="number" step="0.05" id="wbwSightX" value="' + esc(sx[0] || 0) + '"><input type="number" step="0.05" id="wbwSightY" value="' + esc(sx[1] || 0) + '"><input type="number" step="0.05" id="wbwSightZ" value="' + esc(sx[2] || 0) + '"></div></div>',
        '  </div>',
        '  <div class="df-wbwpn-readout" style="margin:6px 0;">Centered ADS Offset: ' + esc(fmtVec(adsOff, 3)) + '  |  Angles: ' + esc(fmtVec(adsPyr, 2)) + ' deg (err ' + esc(fmtNum(adsRes, 5)) + ')</div>',
        '  <div class="df-wbwpn-grid">',
        '    <div class="df-wbwpn-field"><label for="wbwBringupAnim">Equip Animation Clip</label><input type="text" id="wbwBringupAnim" class="mono" value="' + esc(r.bringup_anim || '') + '" placeholder="animations/weapon_bringup.bmd6anim"></div>',
        '    <div class="df-wbwpn-field"><label for="wbwMuzzleTag">Muzzle Socket &amp; Max Pitch</label><div style="display:grid;grid-template-columns:1.3fr 0.7fr;gap:4px;"><input type="text" id="wbwMuzzleTag" class="mono" value="' + esc(r.muzzle_joint || 'tag_flash') + '"><input type="number" step="0.5" id="wbwMaxPitch" value="' + esc(r.max_pitch_deg !== undefined ? r.max_pitch_deg : 10.0) + '"></div></div>',
        '  </div>',
        renderTimelineBars(pr ? pr.frames : null, readyFrame, r.max_pitch_deg || 10.0),
        '  <div style="display:flex;align-items:center;margin-top:6px;"><span class="st-note">First fire ready at frame ' + esc(readyFrame) + ' (' + esc(fmtNum(readyMs, 0)) + ' ms)</span><button type="button" class="btn st-btn small" id="btnWbwSolvePitch" style="margin-left:auto;">Check Equip Timing</button></div>',
        '</div>',
        '</div>'
      ].join('\n');
    }

    function renderSkinMode() {
      var r = state.skinRecipe;
      var si = state.skinInspect;
      var canonJoints = (si && Array.isArray(si.canonical_joints)) ? si.canonical_joints : [];
      var mappings = (si && Array.isArray(si.joint_mappings)) ? si.joint_mappings : [];
      var filt = (state.boneFilter || '').toLowerCase();
      var mappedCount = si ? si.mapped_joint_count : 91;
      var srcCount = si ? si.source_joint_count : 91;

      var rowsHtml = mappings.filter(function (m) {
        if (!filt) return true;
        return String(m.source_joint || '').toLowerCase().indexOf(filt) >= 0 ||
               String(m.target_joint || '').toLowerCase().indexOf(filt) >= 0;
      }).map(function (m) {
        var curTarget = m.target_joint || '';
        var optList = '<option value="">Unmapped</option>' + canonJoints.map(function (cj) {
          return '<option value="' + esc(cj.name) + '"' + (cj.name === curTarget ? ' selected' : '') + '>' + esc(cj.name) + '</option>';
        }).join('');
        return '<tr><td class="mono">' + esc(m.source_joint) + '</td><td class="muted">' + esc(m.region || m.match_kind || '') + '</td><td><select class="wbs-joint-ov" data-src="' + esc(m.source_joint) + '">' + optList + '</select></td></tr>';
      }).join('');

      var subTabsHtml = [
        '<div class="p7-modebar" role="tablist">',
        '  <button type="button" class="p7-modetab' + (state.skinTab === 'remap' ? ' active' : '') + '" data-ssub="remap">' + iconUse('shirt') + '<span>Rig &amp; 91-Bone Map</span></button>',
        '  <button type="button" class="p7-modetab' + (state.skinTab === 'matrix' ? ' active' : '') + '" data-ssub="matrix">' + iconUse('crosshair') + '<span>Matrix &amp; 91-Joint Audit</span></button>',
        '</div>'
      ].join('\n');

      if (state.skinTab === 'matrix') {
        return subTabsHtml + '<div id="wbs-p8-matrix-host"></div>';
      }

      return subTabsHtml + [
        '<div class="p7-pad-body">',
        '<div class="st-section">',
        '  <div class="df-wbwpn-grid">',
        '    <div class="df-wbwpn-field"><label for="wbsLabel">Display Name</label><input type="text" id="wbsLabel" value="' + esc(r.label || '') + '"></div>',
        '    <div class="df-wbwpn-field"><label for="wbsFallback">Base Armor Fallback</label><select id="wbsFallback">' +
               ['default', 'bare_hands', 'praetor'].map(function (fb) {
                 return '<option value="' + fb + '"' + ((r.fallback || 'default') === fb ? ' selected' : '') + '>' + fb + '</option>';
               }).join('') + '</select></div>',
        '    <div class="df-wbwpn-field"><label for="wbsSklPath">Source Skeleton</label><input type="text" id="wbsSklPath" class="mono" value="' + esc(r.skl_path || '') + '" placeholder="meshes/skins/custom.bmd6skl"></div>',
        '    <div class="df-wbwpn-field"><label for="wbsDesc">Description</label><input type="text" id="wbsDesc" value="' + esc(r.description || '') + '"></div>',
        '    <div class="df-wbwpn-field"><label for="wbsFpPath">1st-Person Hands Mesh</label><input type="text" id="wbsFpPath" class="mono" value="' + esc(r.first_person || '') + '" placeholder="Optional override"></div>',
        '    <div class="df-wbwpn-field"><label for="wbsTpPath">3rd-Person Body Mesh</label><input type="text" id="wbsTpPath" class="mono" value="' + esc(r.third_person || '') + '" placeholder="Auto-generated"></div>',
        '  </div>',
        '</div>',
        '<div class="st-section">',
        '  <div class="st-section-head"><h3 class="st-section-title">Player Skeleton Mapping (' + esc(mappedCount + '/' + srcCount) + ' bones)</h3><div class="st-section-actions"><button type="button" class="btn st-btn small" id="btnWbsClearOv">Reset</button><button type="button" class="btn st-btn small" id="btnWbsRemap">Auto-Map Bones</button><button type="button" class="btn st-btn small" id="btnWbsSave">Save</button></div></div>',
        '  <input type="text" id="wbsBoneFilter" value="' + esc(state.boneFilter) + '" placeholder="Filter bone names..." style="height:25px;margin-bottom:4px;">',
        '  <div class="df-wbwpn-table-wrap"><table class="df-flat-table"><thead><tr><th>Source Bone</th><th>Region</th><th>Target Player Bone</th></tr></thead><tbody>' + (rowsHtml || '<tr><td colspan="3" class="muted">Click Auto-Map Bones to inspect 91-bone player bindings.</td></tr>') + '</tbody></table></div>',
        '</div>',
        '</div>'
      ].join('\n');
    }

    function bindEvents() {
      var q = function (s) { return el.querySelector(s); };
      var isWpn = (state.mode === 'weapons');

      var tabWpn = q('#btnModeWeapons');
      var tabSkn = q('#btnModeSkins');
      var tabItm = q('#btnModeItems');
      if (tabWpn) tabWpn.addEventListener('click', function () { state.mode = 'weapons'; loadWeaponData(state.currentWeapon); });
      if (tabSkn) tabSkn.addEventListener('click', function () { state.mode = 'skins'; loadSkinData(state.currentSkin); });
      if (tabItm) tabItm.addEventListener('click', function () { state.mode = 'items'; render(); });

      Array.prototype.forEach.call(el.querySelectorAll('[data-ssub]'), function (btn) {
        btn.addEventListener('click', function () {
          state.skinTab = btn.getAttribute('data-ssub') || 'remap';
          render();
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-wsub]'), function (btn) {
        btn.addEventListener('click', function () {
          state.wpnTab = btn.getAttribute('data-wsub') || 'feel';
          render();
        });
      });

      var slugInp = q('#wbwSlug');
      if (slugInp) {
        slugInp.addEventListener('change', function () {
          var v = slugInp.value.trim();
          if (!v) return;
          if (isWpn) loadWeaponData(v);
          else loadSkinData(v);
        });
      }

      var tplSel = q('#wbwTplSel');
      if (tplSel) {
        tplSel.addEventListener('change', function () {
          state.templateId = tplSel.value;
          applyWeaponTemplate(state.weaponRecipe, state.templateId);
          state.wpnTab = 'feel';
          if (api && api.post) {
            api.post({ cmd: 'composerInit', domain: 'weapon', name: state.currentWeapon, templateId: state.templateId });
          }
          state.status = 'Loaded ' + state.weaponRecipe.label + ' feel & spread preset.';
          render();
        });
      }

      var viewDeclBtn = q('#btnWbwViewDecl');
      if (viewDeclBtn) {
        viewDeclBtn.addEventListener('click', function () {
          if (isWpn) {
            collectWeaponForm();
            var rel = 'entities/' + state.currentWeapon + '.decl';
            var txt = generateWeaponDecl();
            if (api && api.viewGeneratedCode) api.viewGeneratedCode(rel, txt, 'decl');
            else if (api && api.openFile) api.openFile(rel, txt);
          } else {
            collectSkinForm();
            var srel = 'player/skins/' + state.currentSkin + '.decl';
            var stxt = generateSkinDecl();
            if (api && api.viewGeneratedCode) api.viewGeneratedCode(srel, stxt, 'decl');
            else if (api && api.openFile) api.openFile(srel, stxt);
          }
        });
      }

      var openLuaBtn = q('#btnWbwOpenLua');
      if (openLuaBtn) {
        openLuaBtn.addEventListener('click', function () {
          collectWeaponForm();
          var rel = 'scripts/weapon_' + state.currentWeapon + '.lua';
          var fallbackLua = 'api = 1\n-- Weapon behavior script for ' + state.currentWeapon + '\nlocal M = {}\nreturn M\n';
          if (api && api.viewGeneratedCode) api.viewGeneratedCode(rel, fallbackLua, 'lua');
          else if (api && api.openFile) api.openFile(rel, fallbackLua);
        });
      }

      if (isWpn) {
        Array.prototype.forEach.call(el.querySelectorAll('[data-range-m]'), function (btn) {
          btn.addEventListener('click', function () {
            state.rangeMeters = Number(btn.getAttribute('data-range-m')) || 10;
            render();
          });
        });

        var syncBallisticsLive = function (rerenderFull) {
          collectWeaponForm();
          var lbl = q('#wbwSpreadLbl');
          if (lbl) lbl.textContent = Number(state.weaponRecipe.spread_deg || 0).toFixed(1) + ' deg';
          var preview = pushWeaponOverlay();
          if (rerenderFull) {
            render();
          } else {
            if (q('#wbwSpreadWrap')) q('#wbwSpreadWrap').innerHTML = renderSpreadSvg(preview);
            if (q('#wbwRecoilWrap')) q('#wbwRecoilWrap').innerHTML = renderRecoilSvg(preview);
          }
        };

        var spRange = q('#wbwSpread');
        if (spRange) spRange.addEventListener('input', function () { syncBallisticsLive(false); });
        ['#wbwLabel', '#wbwSlot', '#wbwFireMode', '#wbwFireInt', '#wbwPellets', '#wbwBloom', '#wbwRecPitch', '#wbwRecYaw', '#wbwRecRecov', '#wbwAmmo', '#wbwClip', '#wbwStartAmmo', '#wbwMaxAmmo', '#wbwToybox'].forEach(function (sid) {
          var inp = q(sid);
          if (inp) inp.addEventListener('change', function () { syncBallisticsLive(sid === '#wbwAmmo' || sid === '#wbwFireInt'); });
        });

        var btnSolveAds = q('#btnWbwSolveAds');
        if (btnSolveAds) {
          btnSolveAds.addEventListener('click', async function () {
            var rec = collectWeaponForm();
            var p = { name: rec.name, skl_path: rec.skl_path, ads_anim: rec.ads_anim, sight_tag: rec.sight_tag, eye_relief_x: rec.eye_relief_x };
            var sx = parseFloat((q('#wbwSightX') || {}).value || '0');
            var sy = parseFloat((q('#wbwSightY') || {}).value || '0');
            var sz = parseFloat((q('#wbwSightZ') || {}).value || '0');
            if (!rec.skl_path || sx !== 0 || sy !== 0 || sz !== 0) p.sight_pos = [sx, sy, sz];
            if (!rec.skl_path) p.sight_angles_pyr = [0, 0, 0];
            var res = await rpc('weapons', 'solve_ads_sight', p);
            if (res && res.ok && res.data) {
              state.adsResult = res.data;
              rec.ads_offset_xyz = res.data.ads_offset_xyz || rec.ads_offset_xyz;
              rec.ads_angles_pyr = res.data.ads_angles_pyr || rec.ads_angles_pyr;
              rec.ads_quat = res.data.ads_quat || rec.ads_quat;
              rec.ads_residual = res.data.residual || 0;
              toast('Centered iron-sight offset.', 'ok');
              render();
            } else {
              toast((res && res.error) || 'Sight alignment failed.', 'err');
            }
          });
        }

        var btnSolvePitch = q('#btnWbwSolvePitch');
        if (btnSolvePitch) {
          btnSolvePitch.addEventListener('click', async function () {
            var rec = collectWeaponForm();
            var res = await rpc('weapons', 'solve_barrel_pitch', { name: rec.name, skl_path: rec.skl_path, bringup_anim: rec.bringup_anim, muzzle_tag: rec.muzzle_joint, max_pitch_deg: rec.max_pitch_deg });
            if (res && res.ok && res.data) {
              state.pitchResult = res.data;
              rec.aim_ready_frame = res.data.aim_ready_frame || 0;
              rec.aim_ready_ms = res.data.aim_ready_ms || 0;
              toast('Equip ready at frame ' + rec.aim_ready_frame, 'ok');
              if (api && api.requestViewportRefresh) api.requestViewportRefresh();
              render();
            } else {
              toast((res && res.error) || 'Equip timing check requires skeleton and bringup clip.', 'err');
            }
          });
        }

        var btnSave = q('#btnWbwSave');
        if (btnSave) {
          btnSave.addEventListener('click', async function () {
            var rec = collectWeaponForm();
            var res = await rpc('weapons', 'save_weapon_recipe', { name: rec.name, recipe: rec });
            if (res && res.ok && res.data) {
              if (res.data.recipe) state.weaponRecipe = Object.assign(state.weaponRecipe, res.data.recipe);
              toast('Saved weapon recipe.', 'ok');
              await loadWeaponData(rec.name);
            } else {
              toast((res && res.error) || 'Save failed.', 'err');
            }
          });
        }

        var btnCook = q('#btnWbwCook');
        if (btnCook) {
          btnCook.addEventListener('click', async function () {
            var rec = collectWeaponForm();
            if (api && api.post) {
              api.post({
                cmd: 'composerSaveCompile',
                domain: 'weapon',
                relPath: '.studio/weapons/' + rec.name + '.weapon.json',
                content: JSON.stringify(rec, null, 2)
              });
            }
            if (!api || !api.getModDir || !api.getModDir()) {
              state.status = 'Prepared weapon declaration for ' + rec.name + '.';
              render();
              return;
            }
            var res = await rpc('weapons', 'cook_weapon', { name: rec.name, recipe: rec });
            if (res && res.ok && res.data) {
              if (res.data.recipe) state.weaponRecipe = Object.assign(state.weaponRecipe, res.data.recipe);
              state.status = 'Compiled weapon ' + rec.name + ' + cheatkeep-safe co-op script.';
              toast('Compiled weapon ' + rec.name, 'ok');
              if (api && api.requestViewportRefresh) api.requestViewportRefresh();
              await loadWeaponData(rec.name);
            } else {
              toast((res && res.error) || 'Weapon compile failed.', 'err');
            }
          });
        }
      } else {
        var filtInput = q('#wbsBoneFilter');
        if (filtInput) {
          filtInput.addEventListener('input', function () {
            state.boneFilter = filtInput.value;
            render();
            var nf = q('#wbsBoneFilter');
            if (nf) { nf.focus(); nf.setSelectionRange(nf.value.length, nf.value.length); }
          });
        }
        var ovSelects = el.querySelectorAll('.wbs-joint-ov');
        for (var i = 0; i < ovSelects.length; i++) {
          ovSelects[i].addEventListener('change', function (ev) {
            var srcJoint = ev.target.getAttribute('data-src');
            var dstJoint = ev.target.value;
            state.skinRecipe.joint_overrides = state.skinRecipe.joint_overrides || {};
            if (srcJoint) {
              if (dstJoint) state.skinRecipe.joint_overrides[srcJoint] = dstJoint;
              else delete state.skinRecipe.joint_overrides[srcJoint];
            }
          });
        }
        var btnClearOv = q('#btnWbsClearOv');
        if (btnClearOv) {
          btnClearOv.addEventListener('click', async function () {
            collectSkinForm();
            state.skinRecipe.joint_overrides = {};
            var res = await rpc('skins', 'remap_skin_joints', { name: state.skinRecipe.name, skl_path: state.skinRecipe.skl_path, joint_overrides: {} });
            if (res && res.ok) await loadSkinData(state.skinRecipe.name);
          });
        }
        var btnRemap = q('#btnWbsRemap');
        if (btnRemap) {
          btnRemap.addEventListener('click', async function () {
            var rec = collectSkinForm();
            var res = await rpc('skins', 'remap_skin_joints', { name: rec.name, skl_path: rec.skl_path, joint_overrides: rec.joint_overrides || {} });
            if (res && res.ok && res.data) {
              toast('Mapped ' + res.data.mapped_joint_count + ' player bones.', 'ok');
              await loadSkinData(rec.name);
            } else {
              toast((res && res.error) || 'Bone mapping failed.', 'err');
            }
          });
        }
        var btnSSave = q('#btnWbsSave');
        if (btnSSave) {
          btnSSave.addEventListener('click', async function () {
            var rec = collectSkinForm();
            var res = await rpc('skins', 'save_skin_recipe', { name: rec.name, recipe: rec });
            if (res && res.ok) {
              toast('Saved skin recipe.', 'ok');
              await loadSkinData(rec.name);
            }
          });
        }
        var btnSCook = q('#btnWbwCook');
        if (btnSCook) {
          btnSCook.addEventListener('click', async function () {
            var rec = collectSkinForm();
            var res = await rpc('skins', 'cook_skin', { name: rec.name, recipe: rec });
            if (res && res.ok && res.data) {
              toast('Compiled player skin ' + rec.name, 'ok');
              if (api && api.requestViewportRefresh) api.requestViewportRefresh();
              await loadSkinData(rec.name);
            } else {
              toast((res && res.error) || 'Skin compile failed.', 'err');
            }
          });
        }
      }
    }

    function render() {
      if (!el.isConnected) return;
      var isWpn = (state.mode === 'weapons');
      var isSkn = (state.mode === 'skins');
      var isItm = (state.mode === 'items');
      var listItems = (isWpn ? state.weaponsList : state.skinsList).map(function (x) { return x.name; });
      var curSlug = isWpn ? state.currentWeapon : state.currentSkin;
      if (listItems.indexOf(curSlug) < 0) listItems.unshift(curSlug);

      var tplOpts = [
        ['plasma_burst_rifle',       'Plasma Burst Rifle'],
        ['tactical_scatter_shotgun', 'Scatter Shotgun'],
        ['arc_rail_cannon',          'Arc Rail Cannon'],
        ['melee_crucible',           'Energy Blade']
      ].map(function (t) {
        return '<option value="' + t[0] + '"' + (state.templateId === t[0] ? ' selected' : '') + '>' + esc(t[1]) + '</option>';
      }).join('');

      var hideTopActions = isItm || (isSkn && state.skinTab === 'matrix');

      el.innerHTML = [
        '<div class="p7-studio df-wbwpn-root" id="dfWbWpnRoot">',
        '  <div class="p7-toolbar">',
        '    <div class="ti-segmented" role="tablist" aria-label="Weapons and Skins mode" style="padding:1px;flex:none;">',
        '      <button type="button" class="ti-seg-btn' + (isWpn ? ' active' : '') + '" id="btnModeWeapons" style="height:20px;font-size:10.5px;padding:0 6px;">Weapons</button>',
        '      <button type="button" class="ti-seg-btn' + (isSkn ? ' active' : '') + '" id="btnModeSkins" style="height:20px;font-size:10.5px;padding:0 6px;">Skins</button>',
        '      <button type="button" class="ti-seg-btn' + (isItm ? ' active' : '') + '" id="btnModeItems" style="height:20px;font-size:10.5px;padding:0 6px;">Equipment &amp; Loot</button>',
        '    </div>',
        (!hideTopActions ? ('    <input type="text" id="wbwSlug" list="wbwSlugList" class="mono" value="' + esc(curSlug) + '" placeholder="' + (isWpn ? 'weapon_slug' : 'skin_slug') + '" style="flex:1 1 70px;max-width:92px;">') : ''),
        (!hideTopActions ? ('    <datalist id="wbwSlugList">' + listItems.map(function (n) { return '<option value="' + esc(n) + '"></option>'; }).join('') + '</datalist>') : ''),
        (isWpn ? ('    <select id="wbwTplSel" class="df-tool-select" style="flex:1 1 92px;max-width:128px;padding:0 22px 0 6px;" title="Weapon feel starter">' + tplOpts + '</select>') : ''),
        '    <span class="spacer"></span>',
        (isWpn ? '    <button type="button" class="btn st-btn small" id="btnWbwOpenLua">View Lua</button>' : ''),
        (!hideTopActions ? '    <button type="button" class="btn st-btn small" id="btnWbwViewDecl">View Decl</button>' : ''),
        (!hideTopActions ? ('    <button type="button" class="btn st-btn small primary" id="btnWbwCook">' + (isWpn ? 'Compile Weapon' : 'Cook Skin') + '</button>') : ''),
        '  </div>',
        (isItm ? '<div id="wbw-p8-items-host"></div>' : (isWpn ? (
          '  <div class="p7-modebar" role="tablist">' +
          '    <button type="button" class="p7-modetab' + (state.wpnTab === 'feel' ? ' active' : '') + '" data-wsub="feel">' + iconUse('crosshair') + '<span>Feel, Spread &amp; Recoil</span></button>' +
          '    <button type="button" class="p7-modetab' + (state.wpnTab === 'rig' ? ' active' : '') + '" data-wsub="rig">' + iconUse('bone') + '<span>Sights, Pose &amp; Rig</span></button>' +
          '  </div>' +
          (state.wpnTab === 'rig' ? renderWeaponRigSubView() : renderWeaponFeelSubView())
        ) : renderSkinMode())),
        (!isItm && !(isSkn && state.skinTab === 'matrix') ? ('  <div class="p7-strip"><span>' + esc(state.status) + '</span></div>') : ''),
        '</div>'
      ].join('\n');

      var p8 = window.DoomforgeFrontierStudios;
      if (isItm && p8) {
        var iHost = el.querySelector('#wbw-p8-items-host');
        if (iHost) p8.mountStudio2Items(iHost, api);
      } else if (isSkn && state.skinTab === 'matrix' && p8) {
        var mHost = el.querySelector('#wbs-p8-matrix-host');
        if (mHost) p8.mountStudio9SkinMatrix(mHost, api, { skinSlug: state.currentSkin });
      }

      bindEvents();
    }

    render();
    loadWeaponData(state.currentWeapon);
  }

  window.DfWorkbenches.weapons = { mount: mountWorkbench };
  window.DfWorkbenches.skins = { mount: mountWorkbench };
})();
