/* wb_md6_actors.js -- Phase 7 From-Scratch Visual Enemy & Projectile Composer +
 * Skeletal Rig, Sockets, Hit Zones, Ragdoll Physics, and Animations Workbench.
 * Pure 7-bit ASCII. Styled strictly with studio.css tokens (zero hardcoded hex colors).
 */
(function () {
  'use strict';

  window.DfWorkbenches = window.DfWorkbenches || {};

  var STAGE_TABS = [
    { id: 'contract', label: 'Contract',  icon: 'sliders' },
    { id: 'composer', label: 'Composer',  icon: 'skull' },
    { id: 'rig',      label: 'Rig',       icon: 'bone' },
    { id: 'sockets',  label: 'Sockets',   icon: 'target' },
    { id: 'wounds',   label: 'Hit Zones', icon: 'heart-crack' },
    { id: 'ragdoll',  label: 'Ragdoll',   icon: 'activity' },
    { id: 'anims',    label: 'Anims',     icon: 'circle-play' },
    { id: 'choreo',   label: 'Choreo',    icon: 'swords' },
    { id: 'playable', label: 'Playable',  icon: 'gamepad-2' }
  ];

  var STOCK_CHASSIS = [
    { id: 'imp',        label: 'Imp (monster48, agile)',         hp: 250,  muzzleZ: 58 },
    { id: 'soldier',    label: 'Possessed Soldier (ranged)',     hp: 380,  muzzleZ: 62 },
    { id: 'hellknight', label: 'Hell Knight (monster96, melee)', hp: 1400, muzzleZ: 74 },
    { id: 'baron',      label: 'Baron of Hell (monster128)',     hp: 3200, muzzleZ: 96 },
    { id: 'revenant',   label: 'Revenant (jetpack barrage)',     hp: 950,  muzzleZ: 84 },
    { id: 'mancubus',   label: 'Mancubus (dual cannons)',        hp: 2400, muzzleZ: 68 },
    { id: 'cacodemon',  label: 'Cacodemon (3D flight)',          hp: 1200, muzzleZ: 72 }
  ];

  var BONE_ROLES = [
    { role: 'origin', desc: 'Root motion & ground plane', defaultBone: 'origin' },
    { role: 'hips',   desc: 'Pelvis / center of mass',    defaultBone: 'pelvis' },
    { role: 'head',   desc: 'Look-at & critical headshot', defaultBone: 'head' },
    { role: 'hand_l', desc: 'Left claw / shield mount',   defaultBone: 'l_hand' },
    { role: 'hand_r', desc: 'Right claw / weapon mount',  defaultBone: 'r_hand' },
    { role: 'muzzle', desc: 'Projectile launch socket',   defaultBone: 'tag_muzzle_r' }
  ];

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function iconUse(name, toneCls) {
    return '<svg class="ui-icon' + (toneCls ? ' ' + toneCls : '') + '" aria-hidden="true"><use href="#icon-' + name + '"></use></svg>';
  }

  function fmtVec3(arr) {
    if (!Array.isArray(arr) || arr.length < 3) return '0, 0, 0';
    return Number(arr[0] || 0).toFixed(1) + ', ' +
           Number(arr[1] || 0).toFixed(1) + ', ' +
           Number(arr[2] || 0).toFixed(1);
  }

  function parseVec3(str, fallback) {
    var parts = String(str || '').split(/[\s,]+/).filter(Boolean).map(Number);
    if (parts.length >= 3 && parts.every(Number.isFinite)) {
      return [parts[0], parts[1], parts[2]];
    }
    return fallback || [0, 0, 0];
  }

  function rgbToPickerVal(rgb) {
    var a = Array.isArray(rgb) && rgb.length >= 3 ? rgb : [0.29, 0.62, 1.0];
    function h(x) {
      var n = Math.round(Math.max(0, Math.min(255, Number(x || 0) * 255)));
      return (n < 16 ? '0' : '') + n.toString(16);
    }
    return String.fromCharCode(35) + h(a[0]) + h(a[1]) + h(a[2]);
  }

  function pickerValToRgb(val) {
    var s = String(val || '').replace(/^[^0-9a-fA-F]+/, '');
    if (s.length !== 6) return [0.29, 0.62, 1.0];
    return [
      Number((parseInt(s.slice(0, 2), 16) / 255).toFixed(3)),
      Number((parseInt(s.slice(2, 4), 16) / 255).toFixed(3)),
      Number((parseInt(s.slice(4, 6), 16) / 255).toFixed(3))
    ];
  }

  function ensureLocalStyles() {
    if (document.getElementById('wbmd6-local-styles')) return;
    var st = document.createElement('style');
    st.id = 'wbmd6-local-styles';
    st.textContent = [
      '.wbmd6-row { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }',
      '.wbmd6-grid-2 { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:8px 10px; }',
      '.wbmd6-grid-3 { display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:8px; }',
      '.wbmd6-field { display:flex; flex-direction:column; gap:3px; flex:1 1 120px; min-width:0; }',
      '.wbmd6-field label { font-size:11px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }',
      '.wbmd6-field input, .wbmd6-field select { width:100%; height:25px; }',
      '.wbmd6-metrics { display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:10px; padding:6px 0 2px; border-top:1px solid var(--border); border-bottom:1px solid var(--border); font-variant-numeric:tabular-nums; }',
      '.wbmd6-metric { display:flex; flex-direction:column; gap:1px; }',
      '.wbmd6-metric strong { font-size:12px; font-weight:600; color:var(--text); font-family:Consolas, "Courier New", monospace; }',
      '.wbmd6-metric span { font-size:10.5px; color:var(--muted); }',
      '.wbmd6-xray-bar { height:6px; border-radius:999px; background:var(--border); overflow:hidden; }',
      '.wbmd6-xray-fill { height:100%; background:var(--accent); transition:width 0.2s ease; }',
      '.wbmd6-xray-fill.bad { background:var(--danger); }',
      '.wbmd6-traj-stage { height:142px; }',
      '.wbmd6-root .p7-modetab { padding:0 6px; gap:3px; font-size:11px; }'
    ].join('\n');
    document.head.appendChild(st);
  }

  function toggleRowHtml(id, label, checked) {
    return '<div class="df-wb-toggle-row">' +
      '<span>' + esc(label) + '</span>' +
      '<label class="ti-toggle">' +
        '<input type="checkbox" class="ti-toggle-input" id="' + id + '"' + (checked ? ' checked' : '') + '>' +
        '<span class="ti-toggle-track"></span>' +
      '</label>' +
    '</div>';
  }

  function buildEnemyTemplate(tplId) {
    if (tplId === 'kitbash_cyber_imp') {
      return {
        creationMode: 'kitbash',
        chassis: 'imp',
        displayName: 'Cyber Stalker Imp',
        scale: 1.08,
        health: 420,
        tintRgb: [1.0, 0.42, 0.17],
        emissiveGain: 2.6,
        attachments: [
          { id: 'att_1', role: 'weapon',    bone: 'right_hand', mesh: 'props/uac_plasma_claw',   breakable: false, fsmTrigger: '' },
          { id: 'att_2', role: 'weakpoint', bone: 'chest',      mesh: 'props/argent_core_cell',  breakable: true,  wpHp: 120, fsmTrigger: 'Phase 2 Enrage' }
        ],
        proj: { speed: 1280, gravity: 0.14, homingDeg: 22, burstCount: 3, fanDeg: 18, splashRadius: 72, damage: 24, trailFx: 'effects/plasma_trail' }
      };
    }
    if (tplId === 'custom_rig_boss') {
      return {
        creationMode: 'custom_rig',
        chassis: 'baron',
        displayName: 'Harbinger Construct',
        customMeshPath: '.studio/sources/models/harbinger_boss.glb',
        scale: 1.25,
        health: 4800,
        tintRgb: [0.88, 0.26, 0.21],
        emissiveGain: 3.2,
        attachments: [
          { id: 'att_1', role: 'weakpoint', bone: 'head',       mesh: 'props/crown_resonator',   breakable: true,  wpHp: 600, fsmTrigger: 'Phase 2 Enrage' }
        ],
        proj: { speed: 920, gravity: 0.42, homingDeg: 12, burstCount: 5, fanDeg: 36, splashRadius: 148, damage: 45, trailFx: 'effects/hellfire_ribbon' }
      };
    }
    if (tplId === 'flying_artillery') {
      return {
        creationMode: 'kitbash',
        chassis: 'cacodemon',
        displayName: 'Void Artillery Cacodemon',
        scale: 1.12,
        health: 1650,
        tintRgb: [0.61, 0.42, 1.0],
        emissiveGain: 2.8,
        attachments: [
          { id: 'att_1', role: 'armor',     bone: 'head',       mesh: 'props/chitin_brow_plate', breakable: false, fsmTrigger: '' },
          { id: 'att_2', role: 'weakpoint', bone: 'mouth_core', mesh: 'props/void_bile_sac',     breakable: true,  wpHp: 280, fsmTrigger: 'Stagger Expose' }
        ],
        proj: { speed: 780, gravity: 0.05, homingDeg: 35, burstCount: 3, fanDeg: 24, splashRadius: 128, damage: 36, trailFx: 'effects/void_bolt' }
      };
    }
    return {
      creationMode: 'kitbash',
      chassis: 'hellknight',
      displayName: 'Sentinel Shield Knight',
      customMeshPath: '.studio/sources/models/shield_knight.glb',
      scale: 1.05,
      health: 1850,
      tintRgb: [0.29, 0.62, 1.0],
      emissiveGain: 2.4,
      attachments: [
        { id: 'att_1', role: 'shield',    bone: 'left_forearm', mesh: 'props/argent_riot_shield', breakable: true,  wpHp: 450, fsmTrigger: 'Phase 2 Enrage' },
        { id: 'att_2', role: 'armor',     bone: 'shoulder_r',   mesh: 'props/uac_pauldron_heavy', breakable: false, fsmTrigger: '' },
        { id: 'att_3', role: 'weapon',    bone: 'right_hand',   mesh: 'props/arc_mortar_emitter', breakable: false, fsmTrigger: '' }
      ],
      proj: { speed: 960, gravity: 0.34, homingDeg: 16, burstCount: 3, fanDeg: 22, splashRadius: 112, damage: 32, trailFx: 'effects/argent_sparks' }
    };
  }

  function mountMd6Workbench(el, api) {
    if (!el) return;
    ensureLocalStyles();

    var rawInit = (api && api.initialView) ? String(api.initialView) : '';
    if (rawInit === 'choreographer' || rawInit === 'sync') rawInit = 'choreo';
    else if (rawInit === 'possession' || rawInit === 'playable_demon') rawInit = 'playable';
    var initTab = (rawInit && STAGE_TABS.some(function (t) { return t.id === rawInit; }))
      ? rawInit : 'contract';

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
    var starter = {
      creationMode: 'kitbash',
      chassis: openFieldVal('standin', 'imp'),
      displayName: openFieldVal('name', ''),
      customMeshPath: openFieldVal('mesh', openFieldVal('model', '')),
      scale: 1.0,
      health: parseInt(openFieldVal('health', '200'), 10) || 200,
      tintRgb: [1.0, 1.0, 1.0],
      emissiveGain: 1.0,
      attachments: [],
      proj: { speed: 900, gravity: 0.0, homingDeg: 0, burstCount: 1, fanDeg: 0, splashRadius: 0, damage: 25, trailFx: '' }
    };
    var defaultBoneMap = {};
    BONE_ROLES.forEach(function (br) { defaultBoneMap[br.role] = br.defaultBone; });

    var state = {
      actorName: openStem || '',
      actors: [],
      contractEnemies: [],
      contractRelPath: openRel || '',
      contractFields: {},
      contractOrigFields: {},
      contractDirty: {},
      contractFilter: '',
      contractModOnly: false,
      showBallisticPreview: false,
      activeTab: initTab,
      templateId: 'kitbash_shield_knight',
      comp: starter,
      boneMap: defaultBoneMap,
      attSeq: 10,
      busy: false,
      inspect: null,
      recipe: null,
      lastStatus: 'Select a mod actor to tune all 7 domains (including Glory Kill highlights & co-op 3P parity).'
    };

    if (api && typeof api.onHostMessage === 'function') {
      api.onHostMessage(function (msg) {
        if (!msg || !msg.kind) return;
        if (msg.kind === 'enemyInspectListResult' && msg.ok) {
          state.contractEnemies = Array.isArray(msg.enemies) ? msg.enemies : [];
          if (state.contractEnemies.length > 0) {
            var curOpen = (api.getOpenFile && api.getOpenFile()) || '';
            var matchOpen = state.contractEnemies.find(function (e) { return e.relPath.toLowerCase() === curOpen.toLowerCase(); });
            var pick = matchOpen || state.contractEnemies.find(function (e) { return e.relPath === state.contractRelPath; }) || state.contractEnemies[0];
            if (pick && pick.relPath !== state.contractRelPath) {
              state.contractRelPath = pick.relPath;
              state.actorName = pick.slug || pick.declName;
              if (api.post) api.post({ cmd: 'enemyInspectLoad', relPath: pick.relPath });
            }
          }
          if (state.activeTab === 'contract') render();
        } else if (msg.kind === 'enemyInspectLoadResult' && msg.ok) {
          state.contractRelPath = msg.relPath || state.contractRelPath;
          state.contractFields = Object.assign({}, msg.fields || {});
          state.contractOrigFields = Object.assign({}, msg.fields || {});
          state.contractDirty = {};
          state.lastStatus = 'Loaded ' + state.contractRelPath;
          if (state.activeTab === 'contract') render();
        } else if (msg.kind === 'enemyInspectSaveResult') {
          if (msg.ok) {
            state.contractOrigFields = Object.assign({}, state.contractFields);
            state.contractDirty = {};
            state.lastStatus = 'Saved ' + (msg.relPath || state.contractRelPath) + ' (CST comment-preserving).';
            if (api.toast) api.toast('Saved enemy contract.', 'ok');
            if (api.requestViewportRefresh) api.requestViewportRefresh();
          } else {
            state.lastStatus = msg.error || 'Could not save enemy contract.';
            if (api.toast) api.toast(state.lastStatus, 'err');
          }
          if (state.activeTab === 'contract') render();
        }
      });
    }

    function computeTrajectoryArcs() {
      var p = state.comp.proj;
      var ch = STOCK_CHASSIS[0];
      for (var i = 0; i < STOCK_CHASSIS.length; i++) {
        if (STOCK_CHASSIS[i].id === state.comp.chassis) { ch = STOCK_CHASSIS[i]; break; }
      }
      var z0 = ch.muzzleZ * (state.comp.scale || 1.0);
      var rangeU = 720;
      var g = 800 * (p.gravity || 0);
      var spd = Math.max(150, p.speed || 900);
      var flightT = rangeU / spd;
      var vz0 = ((52 - z0) + 0.5 * g * flightT * flightT) / Math.max(0.05, flightT);

      var count = Math.max(1, Math.min(9, Math.round(p.burstCount || 1)));
      var halfFan = ((p.fanDeg || 0) * 0.5) * (Math.PI / 180);
      var arcs = [];
      for (var b = 0; b < count; b++) {
        var frac = count === 1 ? 0 : ((b / (count - 1)) * 2 - 1);
        var yaw = frac * halfFan;
        var pts = [];
        for (var s = 0; s <= 16; s++) {
          var t = (s / 16) * flightT;
          var d = spd * t;
          var x = d * Math.cos(yaw);
          var y = d * Math.sin(yaw);
          var z = Math.max(0, z0 + vz0 * t - 0.5 * g * t * t);
          pts.push([Number(x.toFixed(1)), Number(y.toFixed(1)), Number(z.toFixed(1))]);
        }
        arcs.push(pts);
      }
      return {
        ok: true,
        actor: state.actorName,
        chassis: state.comp.chassis,
        scale: state.comp.scale,
        muzzle_z: z0,
        splash_radius: p.splashRadius,
        homing_cone_deg: p.homingDeg,
        trail_fx: p.trailFx,
        attachments: state.comp.attachments,
        trajectories: arcs
      };
    }

    function pushEnemyViewportOverlay() {
      var preview = computeTrajectoryArcs();
      if (!state.showBallisticPreview) return preview;
      var vp = window.DoomforgeViewport;
      if (vp && typeof vp.setComposerOverlay === 'function') {
        vp.setComposerOverlay('enemy', preview);
      }
      if (api && api.post) {
        api.post({
          cmd: 'composerPreview',
          domain: 'enemy',
          docJson: JSON.stringify({
            schema: 'doomforge.enemy/1',
            name: state.actorName,
            composer: state.comp,
            bone_roles: state.boneMap
          })
        });
      }
      return preview;
    }

    function generateEnemyDecl() {
      var c = state.comp;
      var p = c.proj;
      var attLines = c.attachments.map(function (a) {
        return '        attachment "' + a.id + '" { role "' + a.role + '" socket "' + a.bone + '" model "' + a.mesh + '"' +
          (a.breakable ? (' breakableHp ' + (a.wpHp || 250) + ' onBreakFsmState "' + (a.fsmTrigger || 'Phase 2 Enrage') + '"') : '') + ' }';
      }).join('\n');
      return [
        '// Doomforge Phase 7 Enemy & Projectile Declaration (entities/' + state.actorName + '.decl)',
        '{',
        '    type "enemy"',
        '    name "' + c.displayName + '"',
        '    standin "' + c.chassis + '"',
        '    toybox yes',
        '    scale ' + Number(c.scale || 1.0).toFixed(2),
        '    health ' + Math.round(c.health || 1200),
        '    emissiveTint { ' + fmtVec3(c.tintRgb || [0.29, 0.62, 1.0]) + ' }',
        '    emissiveGain ' + Number(c.emissiveGain || 2.0).toFixed(2),
        (c.creationMode === 'custom_rig'
          ? ('    model "' + (c.customMeshPath || ('.studio/sources/models/' + state.actorName + '.glb')) + '"\n' +
             '    boneRoles { origin "' + state.boneMap.origin + '" hips "' + state.boneMap.hips + '" head "' + state.boneMap.head + '" handL "' + state.boneMap.hand_l + '" handR "' + state.boneMap.hand_r + '" muzzle "' + state.boneMap.muzzle + '" }')
          : '    creationMode "stock_kitbash"'),
        '    attachments {',
        attLines,
        '    }',
        '    projectileAttack {',
        '        projectileDecl "projectiles/' + state.actorName + '_orb.decl"',
        '        speed ' + Math.round(p.speed),
        '        gravityScale ' + Number(p.gravity).toFixed(2),
        '        homingConeDeg ' + Math.round(p.homingDeg),
        '        burstCount ' + Math.round(p.burstCount),
        '        burstFanDeg ' + Math.round(p.fanDeg),
        '        splashRadius ' + Math.round(p.splashRadius),
        '        damage ' + Math.round(p.damage),
        '        trailFx "' + p.trailFx + '"',
        '    }',
        '}',
        ''
      ].join('\n');
    }

    function renderTrajectorySvg(preview) {
      var vw = 440, vh = 142;
      var padL = 32, padR = 26, padB = 22, padT = 14;
      var plotW = vw - padL - padR;
      var plotH = vh - padT - padB;
      var maxX = 760, maxZ = 220;

      function sx(x) { return padL + (Math.min(maxX, Math.max(0, x)) / maxX) * plotW; }
      function sz(z) { return (vh - padB) - (Math.min(maxZ, Math.max(0, z)) / maxZ) * plotH; }

      var parts = [];
      parts.push('<line x1="' + padL + '" y1="' + (vh - padB) + '" x2="' + (vw - padR) + '" y2="' + (vh - padB) + '" stroke="var(--border2)" stroke-width="1.2" />');
      for (var gx = 180; gx <= 720; gx += 180) {
        var px = sx(gx);
        parts.push('<line x1="' + px.toFixed(1) + '" y1="' + padT + '" x2="' + px.toFixed(1) + '" y2="' + (vh - padB) + '" stroke="color-mix(in srgb, var(--border) 60%, transparent)" stroke-width="1" stroke-dasharray="3 3" />');
        parts.push('<text x="' + px.toFixed(1) + '" y="' + (vh - 7) + '" fill="var(--muted)" font-size="9.5" font-family="Consolas, monospace" text-anchor="middle">' + (gx / 52.5).toFixed(1) + 'm</text>');
      }

      /* Demon muzzle marker on left & 83u Slayer silhouette on right */
      var mzY = sz(preview.muzzle_z || 72);
      parts.push('<rect x="' + (padL - 8) + '" y="' + mzY.toFixed(1) + '" width="10" height="' + (vh - padB - mzY).toFixed(1) + '" fill="color-mix(in srgb, var(--asset-rust) 36%, var(--panel2))" stroke="var(--asset-rust)" stroke-width="1.2" />');

      var slayerX = sx(720);
      var slayerTop = sz(92);
      var slayerEye = sz(83);
      parts.push('<rect x="' + (slayerX - 6).toFixed(1) + '" y="' + slayerTop.toFixed(1) + '" width="12" height="' + (vh - padB - slayerTop).toFixed(1) + '" fill="color-mix(in srgb, var(--asset-teal) 26%, transparent)" stroke="var(--asset-teal)" stroke-width="1.2" />');
      parts.push('<circle cx="' + slayerX.toFixed(1) + '" cy="' + slayerEye.toFixed(1) + '" r="2.5" fill="var(--accent)" />');

      /* Splash sphere radius around impact */
      var arcs = preview.trajectories || [];
      var midArc = arcs[Math.floor(arcs.length * 0.5)] || [];
      var lastPt = midArc[midArc.length - 1] || [720, 0, 48];
      var spR = Math.max(4, (preview.splash_radius / maxX) * plotW);
      parts.push('<circle cx="' + sx(lastPt[0]).toFixed(1) + '" cy="' + sz(lastPt[2]).toFixed(1) + '" r="' + spR.toFixed(1) + '" fill="color-mix(in srgb, var(--asset-rust) 16%, transparent)" stroke="var(--asset-rust)" stroke-width="1.2" stroke-dasharray="4 3" />');

      /* Trajectory curve(s) */
      for (var a = 0; a < arcs.length; a++) {
        var pts = arcs[a];
        var d = pts.map(function (pt, i) {
          var zOff = pt[2] + pt[1] * 0.12;
          return (i === 0 ? 'M ' : 'L ') + sx(pt[0]).toFixed(1) + ' ' + sz(zOff).toFixed(1);
        }).join(' ');
        parts.push('<path d="' + d + '" fill="none" stroke="' + (a === Math.floor(arcs.length * 0.5) ? 'var(--accent)' : 'var(--asset-gold)') + '" stroke-width="' + (a === Math.floor(arcs.length * 0.5) ? '2.2' : '1.3') + '" />');
      }

      parts.push('<text x="' + (padL + 10) + '" y="' + (padT + 10) + '" fill="var(--muted)" font-size="9.5" font-family="Consolas, monospace">' +
        Math.round(state.comp.proj.speed) + ' u/s | Fan ' + state.comp.proj.burstCount + 'x (' + state.comp.proj.fanDeg + ' deg) | Splash ' + state.comp.proj.splashRadius + 'u | Slayer 83u ref</text>');

      return '<svg class="p7-vis-svg" id="wbmd6-traj-svg" viewBox="0 0 ' + vw + ' ' + vh + '" preserveAspectRatio="none">' + parts.join('') + '</svg>';
    }

    function renderComposerTab() {
      var c = state.comp;
      var p = c.proj;
      var preview = pushEnemyViewportOverlay();
      var isKit = (c.creationMode !== 'custom_rig');

      var attRows = c.attachments.map(function (a, idx) {
        var icon = a.role === 'weakpoint' ? 'heart-crack' : (a.role === 'shield' ? 'shield' : (a.role === 'weapon' ? 'crosshair' : 'package'));
        var tone = a.role === 'weakpoint' ? 'ab-rust' : (a.role === 'shield' ? 'ab-teal' : 'ab-gold');
        var meta = a.bone + (a.breakable ? (' -> ' + (a.fsmTrigger || 'Phase 2')) : '');
        return '<div class="p7-outliner-row">' +
          iconUse(icon, tone) +
          '<span class="p7-outliner-name mono">' + esc(a.mesh) + '</span>' +
          '<span class="p7-outliner-meta">' + esc(meta) + '</span>' +
          '<button type="button" class="p7-mini-btn" data-del-att="' + idx + '" title="Remove attachment">' + iconUse('trash-2') + '</button>' +
        '</div>';
      }).join('');

      var boneRows = BONE_ROLES.map(function (br) {
        return '<div class="p7-pg-row">' +
          '<div class="p7-pg-lbl" title="' + esc(br.desc) + '"><span class="mono">' + esc(br.role) + '</span></div>' +
          '<div class="p7-pg-ctl">' +
            '<input type="text" class="mono" data-bone-role="' + esc(br.role) + '" value="' + esc(state.boneMap[br.role] || br.defaultBone) + '">' +
            '<span class="p7-unit">' + esc(br.desc) + '</span>' +
          '</div>' +
        '</div>';
      }).join('');

      return [
        /* Creation Mode Switch */
        '<div class="p7-subbar">',
        '  <span class="muted">Creation Mode</span>',
        '  <div class="ti-segmented" role="tablist">',
        '    <button type="button" class="ti-seg-btn' + (isKit ? ' active' : '') + '" data-cmode="kitbash">Stock Demon Kitbash</button>',
        '    <button type="button" class="ti-seg-btn' + (!isKit ? ' active' : '') + '" data-cmode="custom_rig">Custom .glb/.fbx Rig Mapper</button>',
        '  </div>',
        '</div>',

        '<div class="p7-pg">',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Display Name</div>',
        '    <div class="p7-pg-ctl"><input type="text" id="wbmd6-c-name" value="' + esc(c.displayName) + '"></div>',
        '  </div>',
        (isKit ? (
          '  <div class="p7-pg-row">' +
          '    <div class="p7-pg-lbl">Base Demon Chassis</div>' +
          '    <div class="p7-pg-ctl"><select id="wbmd6-c-chassis">' +
                 STOCK_CHASSIS.map(function (ch) {
                   return '<option value="' + ch.id + '"' + (c.chassis === ch.id ? ' selected' : '') + '>' + esc(ch.label) + '</option>';
                 }).join('') +
          '    </select></div>' +
          '  </div>'
        ) : (
          '  <div class="p7-pg-row">' +
          '    <div class="p7-pg-lbl">Source .glb / .fbx</div>' +
          '    <div class="p7-pg-ctl">' +
          '      <input type="text" class="mono" id="wbmd6-c-mesh" value="' + esc(c.customMeshPath || ('.studio/sources/models/' + state.actorName + '.glb')) + '">' +
          '      <select id="wbmd6-c-chassis" style="max-width:112px;" title="AI Behavior Standin">' +
                   STOCK_CHASSIS.map(function (ch) {
                     return '<option value="' + ch.id + '"' + (c.chassis === ch.id ? ' selected' : '') + '>' + esc(ch.id) + '</option>';
                   }).join('') +
          '      </select>' +
          '    </div>' +
          '  </div>'
        )),
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Scale &amp; Health Pool</div>',
        '    <div class="p7-pg-ctl">',
        '      <input type="number" class="mono" id="wbmd6-c-scale" step="0.05" min="0.4" max="3.0" value="' + Number(c.scale || 1.0).toFixed(2) + '">',
        '      <input type="number" class="mono" id="wbmd6-c-hp" step="50" min="50" max="25000" value="' + Math.round(c.health || 1200) + '">',
        '      <span class="p7-unit">x / HP</span>',
        '    </div>',
        '  </div>',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Emissive Tint &amp; HDR</div>',
        '    <div class="p7-pg-ctl">',
        '      <input type="color" id="wbmd6-c-tint" value="' + esc(rgbToPickerVal(c.tintRgb)) + '">',
        '      <input type="range" id="wbmd6-c-gain" min="0.5" max="6.0" step="0.1" value="' + Number(c.emissiveGain || 2.4) + '">',
        '      <span class="p7-unit" id="wbmd6-c-gain-lbl">' + Number(c.emissiveGain || 2.4).toFixed(1) + 'x</span>',
        '    </div>',
        '  </div>',
        '</div>',

        (isKit ? [
          '<div class="p7-cat-head">' + iconUse('shield', 'ab-teal') + '<span>Socketed Kitbash &amp; Breakable Weakpoints</span><span class="p7-cat-meta">' + c.attachments.length + ' attached</span></div>',
          '<div class="p7-outliner" style="max-height:112px;">' + (attRows || '<div class="list-empty">No socketed attachments yet.</div>') + '</div>',
          '<div class="p7-subbar" style="flex-wrap:nowrap;">',
          '  <select id="wbmd6-att-role" style="flex:1 1 88px;min-width:0;"><option value="weakpoint">Weakpoint</option><option value="shield">Shield</option><option value="armor">Armor</option><option value="weapon">Weapon</option></select>',
          '  <select id="wbmd6-att-bone" class="mono" style="flex:1 1 84px;min-width:0;"><option value="left_forearm">left_forearm</option><option value="chest">chest</option><option value="head">head</option><option value="right_hand">right_hand</option><option value="shoulder_l">shoulder_l</option><option value="shoulder_r">shoulder_r</option><option value="back_mount">back_mount</option></select>',
          '  <input type="text" class="mono" id="wbmd6-att-mesh" value="props/argent_core_cell" style="flex:1.2 1 92px;min-width:0;">',
          '  <select id="wbmd6-att-fsm" style="flex:1 1 92px;min-width:0;" title="AI State Machine phase triggered when weakpoint breaks"><option value="Phase 2 Enrage">-&gt; Phase 2</option><option value="Stagger Expose">-&gt; Stagger</option><option value="Summon Wolf">-&gt; Summon</option><option value="">No trigger</option></select>',
          '  <button type="button" class="btn st-btn small" id="wbmd6-add-att" style="flex:none;">+ Attach</button>',
          '</div>'
        ].join('\n') : [
          '<div class="p7-cat-head">' + iconUse('bone', 'ab-blue') + '<span>Canonical AI Bone-Role Mapper</span><span class="p7-cat-meta">6 required sockets</span></div>',
          '<div class="p7-pg">' + boneRows + '</div>'
        ].join('\n')),

        /* Visual Projectile & Attack Designer */
        '<div class="p7-cat-head">' + iconUse('target', 'ab-rust') + '<span>Visual Projectile &amp; Attack Designer</span><span class="p7-cat-meta">Live 3D viewport arcs</span></div>',
        '<div class="p7-stage wbmd6-traj-stage" id="wbmd6-traj-wrap">' + renderTrajectorySvg(preview) + '</div>',
        '<div class="p7-pg">',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Speed &amp; Gravity Arc</div>',
        '    <div class="p7-pg-ctl">',
        '      <input type="range" id="wbmd6-p-spd" min="250" max="2800" step="25" value="' + Math.round(p.speed) + '">',
        '      <input type="range" id="wbmd6-p-grav" min="0" max="1.4" step="0.05" value="' + Number(p.gravity) + '">',
        '      <span class="p7-unit" id="wbmd6-p-sg-lbl">' + Math.round(p.speed) + 'u/s | g ' + Number(p.gravity).toFixed(2) + '</span>',
        '    </div>',
        '  </div>',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Burst Fan Count / Angle</div>',
        '    <div class="p7-pg-ctl">',
        '      <input type="number" class="mono" id="wbmd6-p-cnt" min="1" max="9" value="' + Math.round(p.burstCount) + '" style="max-width:54px;">',
        '      <input type="range" id="wbmd6-p-fan" min="0" max="60" step="2" value="' + Math.round(p.fanDeg) + '">',
        '      <span class="p7-unit" id="wbmd6-p-fan-lbl">' + Math.round(p.fanDeg) + ' deg</span>',
        '    </div>',
        '  </div>',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Homing Cone &amp; Splash</div>',
        '    <div class="p7-pg-ctl">',
        '      <input type="number" class="mono" id="wbmd6-p-home" min="0" max="90" value="' + Math.round(p.homingDeg) + '" title="Homing cone (deg)">',
        '      <input type="number" class="mono" id="wbmd6-p-splash" min="0" max="360" step="8" value="' + Math.round(p.splashRadius) + '" title="Splash radius (u)">',
        '      <span class="p7-unit">deg / u</span>',
        '    </div>',
        '  </div>',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Trail FX</div>',
        '    <div class="p7-pg-ctl">',
        '      <select id="wbmd6-p-fx">' +
                 ['effects/argent_sparks', 'effects/plasma_trail', 'effects/hellfire_ribbon', 'effects/void_bolt'].map(function (fx) {
                   return '<option value="' + fx + '"' + (p.trailFx === fx ? ' selected' : '') + '>' + fx + '</option>';
                 }).join('') +
        '      </select>',
        '    </div>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function unwrapResult(resp) {
      if (!resp) return null;
      if (resp.data && resp.data.result) return resp.data.result;
      if (resp.result) return resp.result;
      return resp.data || resp;
    }

    function isOk(resp) {
      if (!resp || !resp.ok) return false;
      if (resp.data && resp.data.ok === false) return false;
      return true;
    }

    function callWb(action, params, doneMsg) {
      if (!api || !api.callWorkbench) return Promise.resolve(null);
      if (!api.getModDir || !api.getModDir()) {
        if (api.toast) api.toast('Open a mod workspace first.', 'warn');
        return Promise.resolve(null);
      }
      state.busy = true;
      state.lastStatus = 'Running ' + action + '...';
      render();
      var payload = Object.assign({ actor_name: state.actorName }, params || {});
      return api.callWorkbench('md6', action, payload).then(function (resp) {
        state.busy = false;
        var res = unwrapResult(resp);
        if (isOk(resp)) {
          state.lastStatus = doneMsg || 'Actor updated.';
          if (doneMsg && api.toast) api.toast(doneMsg, 'ok');
          if (api.requestViewportRefresh) api.requestViewportRefresh();
          return refreshActorState().then(function () { return res; });
        }
        var errText = (resp && (resp.error || (resp.data && resp.data.error))) || (action + ' failed');
        state.lastStatus = errText;
        if (api.toast) api.toast(errText, 'err');
        render();
        return null;
      }).catch(function (err) {
        state.busy = false;
        state.lastStatus = String(err);
        render();
        return null;
      });
    }

    function refreshActorState() {
      if (api && api.post) {
        api.post({ cmd: 'composerList', domain: 'enemy' });
        api.post({ cmd: 'enemyInspectList' });
      }
      if (!api || !api.callWorkbench || !api.getModDir || !api.getModDir()) {
        render();
        return Promise.resolve();
      }
      return api.callWorkbench('md6', 'list_actors', {}).then(function (lresp) {
        var lres = unwrapResult(lresp);
        if (lres && Array.isArray(lres.actors)) {
          state.actors = lres.actors;
          if (state.actors.length > 0 && state.actors.indexOf(state.actorName) < 0) {
            state.actorName = state.actors[0];
          }
        }
        return api.callWorkbench('md6', 'inspect_actor', { actor_name: state.actorName });
      }).then(function (resp) {
        var res = unwrapResult(resp);
        if (res) {
          state.inspect = res;
          if (res.recipe) {
            state.recipe = res.recipe;
            if (res.recipe.actor_name) state.actorName = res.recipe.actor_name;
          }
        }
        if (state.activeTab !== 'choreo' && state.activeTab !== 'playable') render();
      }).catch(function () {
        if (state.activeTab !== 'choreo' && state.activeTab !== 'playable') render();
      });
    }

    function renderRigTab(rec, insp) {
      var rigCfg = (rec && rec.rig) || {};
      var jb = (rec && rec.joint_budget) || {};
      var eb = (rec && rec.editor_bounds) || {};
      var nj = insp ? Number(insp.joint_count || 0) : 0;
      var submeshes = (insp && Array.isArray(insp.submeshes)) ? insp.submeshes : [];

      return [
        '<div class="p7-pad-body">',
        '<div class="st-section">',
        '  <div class="st-section-head">',
        '    <h3 class="st-section-title">Skeleton &amp; Mesh Source</h3>',
        '    <button type="button" class="st-link mono" data-open="entities/' + esc(state.actorName) + '.decl">entities/' + esc(state.actorName) + '.decl</button>',
        '  </div>',
        '  <div class="wbmd6-row">',
        '    <div class="wbmd6-field" style="flex:2 1 200px;"><label for="wbmd6-src-path">Model File (.glb, .gltf, .fbx)</label><input id="wbmd6-src-path" class="mono" type="text" placeholder=".studio/sources/models/actor.glb" value="' + esc(rigCfg.source_path || '') + '"></div>',
        '    <div class="wbmd6-field" style="flex:0 0 84px;"><label for="wbmd6-src-scale">Import Scale</label><input id="wbmd6-src-scale" class="mono" type="number" step="0.01" value="' + esc(rigCfg.import_scale || 1.0) + '"></div>',
        '  </div>',
        '  <div class="wbmd6-metrics">',
        '    <div class="wbmd6-metric"><strong>' + nj + ' / 248</strong><span>Skinned Joints</span></div>',
        '    <div class="wbmd6-metric"><strong>' + (insp ? Number(insp.total_verts || 0) : 0) + '</strong><span>Vertices (' + submeshes.length + ' surfaces)</span></div>',
        '    <div class="wbmd6-metric"><strong>' + (insp ? fmtVec3(insp.aabb_max) : '0, 0, 0') + '</strong><span>Bounds Max (units)</span></div>',
        '  </div>',
        '  <div class="wbmd6-row" style="margin-top:6px;">',
        '    <button type="button" class="btn st-btn" data-act="ingest_rig">Import Rig</button>',
        '    <button type="button" class="btn st-btn" data-act="fold_joint_budget">Trim Helper Bones</button>',
        '  </div>',
        toggleRowHtml('wbmd6-fold-helpers', 'Fold leaf helper and twist bones automatically', jb.fold_leaf_helpers !== false),
        toggleRowHtml('wbmd6-simd24', 'Pad small rigs to hardware SIMD bone count', jb.enforce_simd_24 !== false),
        '  <input type="hidden" id="wbmd6-max-joints" value="' + esc(jb.max_joints || 248) + '">',
        '</div>',
        '<div class="st-section">',
        '  <div class="st-section-head"><h3 class="st-section-title">Toybox Display &amp; Selection Bounds</h3></div>',
        '  <div class="wbmd6-grid-2">',
        '    <div class="wbmd6-field"><label for="wbmd6-eb-name">Toybox Name</label><input id="wbmd6-eb-name" type="text" value="' + esc(eb.display_name || state.actorName) + '"></div>',
        '    <div class="wbmd6-field"><label for="wbmd6-eb-cat">Toybox Category</label><input id="wbmd6-eb-cat" type="text" value="' + esc(eb.editor_category || 'Demons/Custom') + '"></div>',
        '    <div class="wbmd6-field"><label for="wbmd6-eb-sfx">Preview Sound</label><input id="wbmd6-eb-sfx" class="mono" type="text" value="' + esc(eb.preview_sfx || 'play_hellknight_alert') + '"></div>',
        '    <div class="wbmd6-field"><label for="wbmd6-eb-pad">Bounds Padding (units)</label><input id="wbmd6-eb-pad" class="mono" type="number" step="0.25" value="' + esc(eb.padding != null ? eb.padding : 0.5) + '"></div>',
        '  </div>',
        '  <div class="wbmd6-row" style="margin-top:6px;"><button type="button" class="btn st-btn" data-act="fit_editor_bounds">Fit Selection Bounds</button></div>',
        '</div>',
        '</div>'
      ].join('\n');
    }

    function renderSocketsTab(rec) {
      var sc = (rec && rec.sockets) || {};
      var items = Array.isArray(sc.items) ? sc.items : [];
      var rows = items.map(function (s, idx) {
        return '<tr><td class="mono">' + esc(s.name) + '</td><td class="mono">' + esc(s.joint) + '</td><td class="mono">' + esc(fmtVec3(s.origin)) + '</td><td><button type="button" class="btn st-btn small danger" data-del-sock="' + idx + '">Remove</button></td></tr>';
      }).join('');

      return [
        '<div class="p7-pad-body"><div class="st-section">',
        '  <div class="st-section-head"><h3 class="st-section-title">Attachment Sockets</h3><span class="st-note">Mirrored to SnapMap editor preview mesh</span></div>',
        '  <table class="df-flat-table"><thead><tr><th>Socket Name</th><th>Parent Bone</th><th>Offset (X, Y, Z)</th><th></th></tr></thead><tbody>' + (rows || '<tr><td colspan="4" class="muted">Default sockets are generated on compile.</td></tr>') + '</tbody></table>',
        '  <div class="wbmd6-grid-3" style="margin-top:6px;">',
        '    <div class="wbmd6-field"><label for="wbmd6-sock-name">Socket Name</label><input id="wbmd6-sock-name" class="mono" type="text" placeholder="tag_fx_eyes"></div>',
        '    <div class="wbmd6-field"><label for="wbmd6-sock-joint">Parent Bone</label><input id="wbmd6-sock-joint" class="mono" type="text" placeholder="head"></div>',
        '    <div class="wbmd6-field"><label for="wbmd6-sock-off">Offset</label><input id="wbmd6-sock-off" class="mono" type="text" value="3, 0, 2"></div>',
        '  </div>',
        '  <div class="wbmd6-row" style="margin-top:6px;"><button type="button" class="btn st-btn" data-act="add_socket">Add Socket</button><button type="button" class="btn st-btn" data-act="set_sockets">Sync Sockets</button></div>',
        '</div></div>'
      ].join('\n');
    }

    function renderWoundsTab(rec) {
      var wc = (rec && rec.wounds) || {};
      var spheres = Array.isArray(wc.spheres) ? wc.spheres : [];
      var hgs = Array.isArray(wc.hit_groups) ? wc.hit_groups : [];
      var xr = wc.headshot_xray || {};
      var ratioPct = Math.min(100, Math.round(Number(xr.occlusion_ratio || 0) * 1000) / 10);
      var xPass = xr.executed ? !!xr.passed : true;
      var hgRows = hgs.map(function (h) {
        return '<tr><td class="mono">' + esc(h.name) + '</td><td class="mono">' + esc(h.joint) + '</td><td class="mono">' + Number(h.radius || 0).toFixed(1) + '</td><td class="mono">' + Number(h.damage_scale || 1).toFixed(2) + 'x</td></tr>';
      }).join('');

      return [
        '<div class="p7-pad-body"><div class="st-section">',
        '  <div class="st-section-head"><h3 class="st-section-title">Hit Zones, Gore Volumes &amp; Headshot Check</h3>' +
             (!xPass ? '<span class="st-pill danger">Occluded ' + ratioPct + '%</span>' : '<span class="st-note">' + (spheres.length || 20) + ' wound volumes</span>') + '</div>',
        '  <div class="wbmd6-xray-bar"><div class="wbmd6-xray-fill' + (xPass ? '' : ' bad') + '" style="width:' + Math.max(4, 100 - ratioPct) + '%;"></div></div>',
        '  <div class="wbmd6-row" style="margin:6px 0;"><button type="button" class="btn st-btn" data-act="xray_scan">Check Headshot Line-of-Sight</button><button type="button" class="btn st-btn" data-act="xray_autotune">Auto-Tune Hitboxes</button><button type="button" class="btn st-btn" data-act="author_wounds">Write Hit Zones</button></div>',
        '  <table class="df-flat-table"><thead><tr><th>Hit Zone</th><th>Bone</th><th>Radius</th><th>Damage</th></tr></thead><tbody>' + (hgRows || '<tr><td colspan="4" class="muted">Click Write Hit Zones or Compile Enemy to generate hit groups.</td></tr>') + '</tbody></table>',
        '</div></div>'
      ].join('\n');
    }

    function renderRagdollTab(rec) {
      var af = (rec && rec.ragdoll_af) || {};
      var bodies = Array.isArray(af.bodies) ? af.bodies : [];
      var cons = Array.isArray(af.constraints) ? af.constraints : [];
      return [
        '<div class="p7-pad-body"><div class="st-section">',
        '  <div class="st-section-head"><h3 class="st-section-title">Ragdoll Physics</h3><span class="st-note">' + bodies.length + ' bodies, ' + cons.length + ' joints</span></div>',
        '  <p class="st-note">Builds articulated ragdoll physics directly from the actor skeleton with safe hinge axes and &lt;= 25.1u joint anchor stretch limits.</p>',
        '  <div class="wbmd6-row"><div class="wbmd6-field" style="max-width:180px;"><label for="wbmd6-af-mass">Total Mass (kg)</label><input id="wbmd6-af-mass" class="mono" type="number" step="5" value="' + esc(af.total_mass || 180) + '"></div><button type="button" class="btn st-btn" data-act="build_ragdoll_af" style="margin-top:16px;">Generate Ragdoll</button></div>',
        '</div></div>'
      ].join('\n');
    }

    function renderAnimsTab(rec) {
      var aw = (rec && rec.animweb) || {};
      var sy = (rec && rec.sync_interactions) || {};
      var sy0 = (Array.isArray(sy.interactions) && sy.interactions[0]) || {};
      var events = (((rec && rec.anim_events) || {}).events) || [];
      var evRows = events.map(function (e, idx) {
        return '<tr><td class="mono">' + esc(e.anim_alias) + '</td><td class="mono">' + Number(e.clamped_frame || 0) + '</td><td class="mono">' + esc(e.command) + '</td><td class="mono">' + esc(e.arg || '') + '</td><td><button type="button" class="btn st-btn small danger" data-del-ev="' + idx + '">Remove</button></td></tr>';
      }).join('');

      return [
        '<div class="p7-pad-body">',
        '<div class="st-section">',
        '  <div class="st-section-head"><h3 class="st-section-title">Pain, Stagger &amp; Glory Kills</h3></div>',
        '  <div class="wbmd6-grid-2">',
        '    <div class="wbmd6-field"><label for="wbmd6-aw-policy">Pain Behavior</label><input id="wbmd6-aw-policy" class="mono" type="text" value="' + esc(aw.pain_policy || 'PAIN_STAGGER_VULNERABLE') + '"></div>',
        '    <div class="wbmd6-field"><label for="wbmd6-aw-gk-ratio">Stagger Health Threshold</label><input id="wbmd6-aw-gk-ratio" class="mono" type="number" step="0.02" value="' + esc(aw.sync_death_health_ratio || 0.28) + '"></div>',
        '  </div>',
        toggleRowHtml('wbmd6-aw-strip-dizzy', 'Suppress overhead dizzy stars on regular gunfire', aw.strip_eternal_dizzy_fx !== false),
        '  <div class="wbmd6-grid-3">',
        '    <div class="wbmd6-field"><label for="wbmd6-sy-app">Takedown Angle</label><input id="wbmd6-sy-app" class="mono" type="text" value="' + esc(sy0.approach || 'front') + '"></div>',
        '    <div class="wbmd6-field"><label for="wbmd6-sy-dist">Sync Distance</label><input id="wbmd6-sy-dist" class="mono" type="number" value="' + esc(sy0.sync_distance || 72) + '"></div>',
        '    <div class="wbmd6-field"><label for="wbmd6-sy-yaw">Victim Yaw (deg)</label><input id="wbmd6-sy-yaw" class="mono" type="number" value="' + esc(sy0.victim_yaw_deg != null ? sy0.victim_yaw_deg : 180) + '"></div>',
        '  </div>',
        '  <div class="wbmd6-row" style="margin-top:6px;"><button type="button" class="btn st-btn" data-act="build_animweb">Update State Graph</button><button type="button" class="btn st-btn" data-act="author_sync_interaction">Write Glory Kill</button></div>',
        '</div>',
        '<div class="st-section">',
        '  <div class="st-section-head"><h3 class="st-section-title">Animation Frame Events</h3></div>',
        '  <table class="df-flat-table"><thead><tr><th>Clip</th><th>Frame</th><th>Event</th><th>Parameter</th><th></th></tr></thead><tbody>' + (evRows || '<tr><td colspan="5" class="muted">No custom frame events added.</td></tr>') + '</tbody></table>',
        '  <div class="wbmd6-grid-2" style="margin-top:6px;">',
        '    <div class="wbmd6-field"><label for="wbmd6-ev-alias">Clip Name</label><input id="wbmd6-ev-alias" class="mono" type="text" value="idle"></div>',
        '    <div class="wbmd6-field"><label for="wbmd6-ev-frame">Frame</label><input id="wbmd6-ev-frame" class="mono" type="number" min="0" value="4"></div>',
        '    <div class="wbmd6-field"><label for="wbmd6-ev-cmd">Event Command</label><input id="wbmd6-ev-cmd" class="mono" type="text" value="ae_sound"></div>',
        '    <div class="wbmd6-field"><label for="wbmd6-ev-arg">Argument</label><input id="wbmd6-ev-arg" class="mono" type="text" placeholder="play_hellknight_step"></div>',
        '  </div>',
        '  <div class="wbmd6-row" style="margin-top:6px;"><button type="button" class="btn st-btn" data-act="add_event">Add Event</button></div>',
        '</div>',
        '</div>'
      ].join('\n');
    }

    var CONTRACT_DOMAINS = [
      { id: 'id', title: '1. Identity, Inheritance & Toybox', rows: [
        { k: 'inherit', label: 'Base Stock / Parent Entity', kind: 'text', rtti: 'inherit' },
        { k: 'displayName', label: 'Display Name', kind: 'text', rtti: 'edit.displayName' },
        { k: 'model', label: 'Render Model (.md6)', kind: 'text', rtti: 'edit.renderModelInfo.model' },
        { k: 'scale', label: 'World Scale', kind: 'number', step: '0.05', rtti: 'edit.renderModelInfo.scale' }
      ]},
      { id: 'vitals', title: '2. Vitals, Armor & Hit Zones', rows: [
        { k: 'maxHealth', label: 'Base / Max Health', kind: 'number', step: '25', rtti: 'edit.actorEditable.entityDamageComponent.maxHealth' },
        { k: 'entityDamage', label: 'Damage Multipliers Decl', kind: 'text', rtti: 'edit.actorEditable.entityDamageComponent.entityDamage' }
      ]},
      { id: 'gk', title: '3. Stagger, Glory Kill Highlights & Sync Finishes', rows: [
        { k: 'gkOutlineEnabled', label: 'Glory Kill Outline Highlight', kind: 'toggle', rtti: 'edit.outlineModel.declOutline', hint: 'outlines/actoroutlines_coop when on' },
        { k: 'gkPulseEnabled', label: 'Glory Kill Skin Pulse & Prompt', kind: 'toggle', rtti: 'edit.syncNoVisuals', hint: 'Toggles skin pulse & prompt' },
        { k: 'staggerEnabled', label: 'Stagger State Enabled', kind: 'toggle', rtti: 'edit.staggerEnabled' },
        { k: 'onlyDieFromGK', label: 'Only Die From Glory Kill', kind: 'toggle', rtti: 'edit.onlyDieFromGK' },
        { k: 'syncDeathHealthRatio', label: 'Stagger Health Ratio', kind: 'number', step: '0.02', rtti: 'edit.syncDeathHealthRatio' },
        { k: 'chainsawMSToOverheat', label: 'Chainsaw Resistance (ms)', kind: 'number', step: '50', rtti: 'edit.chainsawMSToOverheat' }
      ]},
      { id: 'gore', title: '4. Living Gore & Gibs', rows: [
        { k: 'goreGraph', label: 'Gore Graph Decl', kind: 'text', rtti: 'edit.goreComponent.goreGraph' }
      ]},
      { id: 'loco', title: '5. Locomotion, Navigation & IK', rows: [
        { k: 'aasType', label: 'AAS Navigation Hull', kind: 'select', opts: ['aas_monster48', 'aas_monster96', 'aas_monster128'], rtti: 'edit.aiConstants.aasType' },
        { k: 'walkSpeed', label: 'Walk Speed (u/s)', kind: 'number', step: '10', rtti: 'edit.aiConstants.walkSpeed' },
        { k: 'runSpeed', label: 'Run Speed (u/s)', kind: 'number', step: '10', rtti: 'edit.aiConstants.runSpeed' },
        { k: 'turnRate', label: 'Turn Rate (deg/s)', kind: 'number', step: '15', rtti: 'edit.aiConstants.turnRate' },
        { k: 'flightEnabled', label: '3D Flight Navigation', kind: 'toggle', rtti: 'edit.aiConstants.flightEnabled' },
        { k: 'walkIKEnabled', label: 'Ground Foot IK', kind: 'toggle', rtti: 'edit.walkIK.enabled' }
      ]},
      { id: 'wpn', title: '6. Weapons, Melee & Co-op 3P Parity', rows: [
        { k: 'startingInventory', label: 'Starting Inventory', kind: 'text', rtti: 'edit.startingInventory' },
        { k: '__ballistic', label: 'Show Ballistic Preview (Viewport)', kind: 'local_toggle' }
      ]},
      { id: 'brain', title: '7. Lua AI Brain & Boss Phases', rows: [
        { k: 'aggroRadius', label: 'Aggro Radius (units)', kind: 'number', step: '50', rtti: 'edit.aiConstants.aggroRadius' }
      ]}
    ];

    function renderContractTab() {
      var list = state.contractEnemies || [];
      var filt = (state.contractFilter || '').toLowerCase();
      var modOnly = !!state.contractModOnly;
      var dirtyCnt = Object.keys(state.contractDirty || {}).length;

      var selOpts = list.length
        ? list.map(function (e) {
            return '<option value="' + esc(e.relPath) + '"' + (e.relPath === state.contractRelPath ? ' selected' : '') + '>' +
              esc(e.displayName || e.slug) + ' (' + esc(e.slug) + ')</option>';
          }).join('')
        : '<option value="">No mod actors found</option>';

      var sectionsHtml = '';
      if (!state.contractRelPath) {
        sectionsHtml = '<div class="list-empty" style="padding:18px;">No actor declarations found in this mod yet. Use the Composer tab to create a new custom enemy.</div>';
      } else {
        CONTRACT_DOMAINS.forEach(function (dom) {
          var rowHtml = '';
          dom.rows.forEach(function (r) {
            if (filt && (r.label + ' ' + r.k + ' ' + (r.rtti || '')).toLowerCase().indexOf(filt) < 0) return;
            var isMod = !!state.contractDirty[r.k];
            if (modOnly && !isMod) return;
            var cur = (r.k === '__ballistic') ? !!state.showBallisticPreview : state.contractFields[r.k];
            var ctl = '';
            if (r.kind === 'toggle' || r.kind === 'local_toggle') {
              ctl = '<label class="ti-toggle" style="margin-left:auto;">' +
                '<input type="checkbox" class="ti-toggle-input" data-ct-key="' + esc(r.k) + '"' + (cur ? ' checked' : '') + '>' +
                '<span class="ti-toggle-track"></span></label>';
            } else if (r.kind === 'select') {
              ctl = '<select data-ct-key="' + esc(r.k) + '" style="width:100%;height:24px;">' +
                r.opts.map(function (ov) { return '<option value="' + esc(ov) + '"' + (String(cur || '') === ov ? ' selected' : '') + '>' + esc(ov) + '</option>'; }).join('') +
                '</select>';
            } else {
              ctl = '<input type="' + (r.kind === 'number' ? 'number' : 'text') + '"' +
                (r.step ? (' step="' + r.step + '"') : '') +
                ' class="mono" style="width:100%;height:24px;" data-ct-key="' + esc(r.k) + '" value="' + esc(cur == null ? '' : cur) + '">';
            }
            rowHtml += '<div class="df-pg-row' + (isMod ? ' modified' : '') + '" style="display:grid;grid-template-columns:38% 62%;align-items:center;gap:8px;padding:4px 8px;border-bottom:1px solid var(--border);">' +
              '<label class="df-pg-label" title="' + esc(r.rtti || '') + '" style="font-size:11.5px;color:var(--text);">' + esc(r.label) + '</label>' +
              '<div style="display:flex;align-items:center;min-width:0;">' + ctl + '</div></div>';
          });
          if (rowHtml) {
            sectionsHtml += '<div class="df-pg-cat-head" style="padding:5px 8px;font-size:10.5px;font-weight:600;text-transform:uppercase;letter-spacing:0.04em;color:var(--muted);background:var(--chrome);border-bottom:1px solid var(--border);">' + esc(dom.title) + '</div>' + rowHtml;
          }
        });
      }

      return [
        '<div class="p7-pad-body" id="wbmd6-contract-pane" style="padding:0;">',
        '  <div class="p7-toolbar" style="border-bottom:1px solid var(--border);">',
        '    <select id="wbmd6-enemy-sel" class="df-tool-select" style="flex:1 1 180px;" title="Select actor declaration in active mod">' + selOpts + '</select>',
        '    <input type="text" id="wbmd6-ct-filter" placeholder="Filter properties..." value="' + esc(state.contractFilter) + '" style="width:140px;height:24px;padding:0 6px;">',
        '    <label class="df-check" style="font-size:11px;"><input type="checkbox" id="wbmd6-ct-modonly"' + (modOnly ? ' checked' : '') + '><span>Modified</span></label>',
        '    <button type="button" class="btn st-btn small primary" id="wbmd6-ct-save"' + (dirtyCnt ? '' : ' disabled') + '>Save Contract' + (dirtyCnt ? (' (' + dirtyCnt + ')') : '') + '</button>',
        '  </div>',
        '  <div style="flex:1 1 auto;overflow-y:auto;">' + sectionsHtml + '</div>',
        '</div>'
      ].join('\n');
    }

    function render() {
      if (!el.isConnected) return;
      var rec = state.recipe || {};
      var insp = state.inspect || null;
      var actorOpts = state.actors.slice();
      if (actorOpts.indexOf(state.actorName) < 0) actorOpts.unshift(state.actorName);

      var tplOpts = [
        ['kitbash_shield_knight', 'Shield Knight'],
        ['kitbash_cyber_imp',     'Cyber Imp'],
        ['custom_rig_boss',       'Custom Rig Boss'],
        ['flying_artillery',      'Flying Artillery']
      ].map(function (t) {
        return '<option value="' + t[0] + '"' + (state.templateId === t[0] ? ' selected' : '') + '>' + esc(t[1]) + '</option>';
      }).join('');

      var tabsHtml = STAGE_TABS.map(function (t) {
        return '<button type="button" class="p7-modetab' + (state.activeTab === t.id ? ' active' : '') + '" data-tab="' + t.id + '">' +
          iconUse(t.icon) + '<span>' + esc(t.label) + '</span></button>';
      }).join('');

      var isP8Sub = (state.activeTab === 'choreo' || state.activeTab === 'playable');
      var bodyHtml = '';
      if (isP8Sub) bodyHtml = '<div id="wbmd6-p8-host"></div>';
      else if (state.activeTab === 'contract') bodyHtml = renderContractTab();
      else if (state.activeTab === 'composer') bodyHtml = renderComposerTab();
      else if (state.activeTab === 'rig') bodyHtml = renderRigTab(rec, insp);
      else if (state.activeTab === 'sockets') bodyHtml = renderSocketsTab(rec);
      else if (state.activeTab === 'wounds') bodyHtml = renderWoundsTab(rec);
      else if (state.activeTab === 'ragdoll') bodyHtml = renderRagdollTab(rec);
      else bodyHtml = renderAnimsTab(rec);

      el.innerHTML = [
        '<div class="p7-studio wbmd6-root">',
        (!isP8Sub ? [
          '  <div class="p7-toolbar">',
          '    <input id="wbmd6-actor-name" list="wbmd6-actor-list" class="mono" type="text" value="' + esc(state.actorName) + '" style="flex:1 1 76px;max-width:98px;" title="Active Actor slug">',
          '    <datalist id="wbmd6-actor-list">' + actorOpts.map(function (a) { return '<option value="' + esc(a) + '"></option>'; }).join('') + '</datalist>',
          '    <select id="wbmd6-tpl-sel" class="df-tool-select" style="flex:1 1 84px;max-width:108px;padding:0 18px 0 6px;" title="Enemy Composer template">' + tplOpts + '</select>',
          '    <span class="spacer"></span>',
          '    <button type="button" class="btn st-btn small" id="wbmd6-open-fsm" title="Edit AI &amp; boss phases in State Machine">Open AI State Machine</button>',
          '    <button type="button" class="btn st-btn small" id="wbmd6-view-decl" title="Open generated enemy .decl in Code tab">View Decl</button>',
          '    <button type="button" class="btn st-btn small primary" id="wbmd6-compile-btn"' + (state.busy ? ' disabled' : '') + '>Compile Enemy</button>',
          '  </div>'
        ].join('\n') : ''),
        '  <div class="p7-modebar" role="tablist">' + tabsHtml + '</div>',
        bodyHtml,
        (!isP8Sub ? ('  <div class="p7-strip"><span>' + esc(state.lastStatus) + '</span></div>') : ''),
        '</div>'
      ].join('\n');

      if (isP8Sub) {
        var host = el.querySelector('#wbmd6-p8-host');
        var p8 = window.DoomforgeFrontierStudios;
        if (host && p8) {
          if (state.activeTab === 'choreo') p8.mountStudio8Choreo(host, api, { actorName: state.actorName });
          else p8.mountStudio1Playable(host, api);
        }
      }

      bindEvents();
    }

    function valOf(id) {
      var n = el.querySelector('#' + id);
      return n ? n.value : '';
    }

    function checkedOf(id) {
      var n = el.querySelector('#' + id);
      return !!(n && n.checked);
    }

    function bindEvents() {
      var q = function (s) { return el.querySelector(s); };

      var actorInp = q('#wbmd6-actor-name');
      if (actorInp) {
        actorInp.addEventListener('change', function () {
          var v = actorInp.value.trim();
          if (v) {
            state.actorName = v;
            refreshActorState();
          }
        });
      }

      var tplSel = q('#wbmd6-tpl-sel');
      if (tplSel) {
        tplSel.addEventListener('change', function () {
          state.templateId = tplSel.value;
          state.comp = buildEnemyTemplate(state.templateId);
          state.activeTab = 'composer';
          if (api && api.post) {
            api.post({ cmd: 'composerInit', domain: 'enemy', name: state.actorName, templateId: state.templateId });
          }
          state.lastStatus = 'Loaded ' + state.comp.displayName + ' composer preset.';
          render();
        });
      }

      var fsmBtn = q('#wbmd6-open-fsm');
      if (fsmBtn) {
        fsmBtn.addEventListener('click', function () {
          if (api && api.openAiStateMachine) api.openAiStateMachine(state.actorName);
        });
      }

      var viewDeclBtn = q('#wbmd6-view-decl');
      if (viewDeclBtn) {
        viewDeclBtn.addEventListener('click', function () {
          var rel = 'entities/' + state.actorName + '.decl';
          var txt = generateEnemyDecl();
          if (api && api.viewGeneratedCode) api.viewGeneratedCode(rel, txt, 'decl');
          else if (api && api.openFile) api.openFile(rel, txt);
        });
      }

      var compBtn = q('#wbmd6-compile-btn');
      if (compBtn) {
        compBtn.addEventListener('click', function () {
          var sidecar = JSON.stringify({
            schema: 'doomforge.enemy/1',
            name: state.actorName,
            composer: state.comp,
            bone_roles: state.boneMap
          }, null, 2);
          if (api && api.post) {
            api.post({
              cmd: 'composerSaveCompile',
              domain: 'enemy',
              relPath: '.studio/actors/' + state.actorName + '.enemy.json',
              content: sidecar
            });
          }
          if (api && api.getModDir && api.getModDir()) {
            var p = {};
            var src = valOf('wbmd6-src-path') || (state.comp.creationMode === 'custom_rig' ? state.comp.customMeshPath : '');
            if (src) p.input_path = src;
            callWb('cook_actor', p, 'Compiled enemy ' + state.actorName + ', projectile decl, and Toybox preview.');
          } else {
            state.lastStatus = 'Prepared enemy + projectile declarations for ' + state.actorName + '.';
            render();
          }
        });
      }

      Array.prototype.forEach.call(el.querySelectorAll('[data-tab]'), function (btn) {
        btn.addEventListener('click', function () {
          state.activeTab = btn.getAttribute('data-tab') || 'contract';
          render();
        });
      });

      /* 7-Domain Custom Enemy Contract tab bindings */
      var enemySel = q('#wbmd6-enemy-sel');
      if (enemySel) {
        enemySel.addEventListener('change', function () {
          var rel = enemySel.value;
          if (!rel) return;
          state.contractRelPath = rel;
          var hit = (state.contractEnemies || []).find(function (e) { return e.relPath === rel; });
          if (hit) state.actorName = hit.slug || state.actorName;
          if (api && api.post) api.post({ cmd: 'enemyInspectLoad', relPath: rel });
          if (api && api.openFile) api.openFile(rel);
        });
      }
      var ctFilter = q('#wbmd6-ct-filter');
      if (ctFilter) {
        ctFilter.addEventListener('input', function () {
          state.contractFilter = ctFilter.value || '';
          var selStart = ctFilter.selectionStart;
          render();
          var nf = el.querySelector('#wbmd6-ct-filter');
          if (nf) { nf.focus(); try { nf.setSelectionRange(selStart, selStart); } catch (e) {} }
        });
      }
      var ctMod = q('#wbmd6-ct-modonly');
      if (ctMod) {
        ctMod.addEventListener('change', function () {
          state.contractModOnly = !!ctMod.checked;
          render();
        });
      }
      Array.prototype.forEach.call(el.querySelectorAll('[data-ct-key]'), function (inp) {
        inp.addEventListener('change', function () {
          var k = inp.getAttribute('data-ct-key');
          if (k === '__ballistic') {
            state.showBallisticPreview = !!inp.checked;
            var vp = window.DoomforgeViewport;
            if (state.showBallisticPreview) pushEnemyViewportOverlay();
            else if (vp && typeof vp.setComposerOverlay === 'function') vp.setComposerOverlay('none', null);
            return;
          }
          var v = (inp.type === 'checkbox') ? !!inp.checked : inp.value;
          state.contractFields[k] = v;
          if (String(v) !== String(state.contractOrigFields[k])) state.contractDirty[k] = true;
          else delete state.contractDirty[k];
          var sb = el.querySelector('#wbmd6-ct-save');
          var cnt = Object.keys(state.contractDirty).length;
          if (sb) { sb.disabled = cnt === 0; sb.textContent = 'Save Contract' + (cnt ? (' (' + cnt + ')') : ''); }
          var row = inp.closest('.df-pg-row');
          if (row) row.classList.toggle('modified', !!state.contractDirty[k]);
        });
      });
      var ctSave = q('#wbmd6-ct-save');
      if (ctSave) {
        ctSave.addEventListener('click', function () {
          if (!state.contractRelPath) return;
          var patches = {};
          var rttiMap = {
            inherit: 'inherit',
            displayName: 'edit.displayName',
            model: 'edit.renderModelInfo.model',
            scale: 'edit.renderModelInfo.scale',
            maxHealth: 'edit.actorEditable.entityDamageComponent.maxHealth',
            entityDamage: 'edit.actorEditable.entityDamageComponent.entityDamage',
            staggerEnabled: 'edit.staggerEnabled',
            onlyDieFromGK: 'edit.onlyDieFromGK',
            syncDeathHealthRatio: 'edit.syncDeathHealthRatio',
            chainsawMSToOverheat: 'edit.chainsawMSToOverheat',
            goreGraph: 'edit.goreComponent.goreGraph',
            aasType: 'edit.aiConstants.aasType',
            walkSpeed: 'edit.aiConstants.walkSpeed',
            runSpeed: 'edit.aiConstants.runSpeed',
            turnRate: 'edit.aiConstants.turnRate',
            flightEnabled: 'edit.aiConstants.flightEnabled',
            walkIKEnabled: 'edit.walkIK.enabled',
            startingInventory: 'edit.startingInventory',
            aggroRadius: 'edit.aiConstants.aggroRadius'
          };
          Object.keys(state.contractDirty).forEach(function (k) {
            if (k === 'gkOutlineEnabled') {
              patches['edit.outlineModel.declOutline'] = state.contractFields[k] ? 'outlines/actoroutlines_coop' : '';
            } else if (k === 'gkPulseEnabled') {
              patches['edit.syncNoVisuals'] = !state.contractFields[k];
            } else if (rttiMap[k]) {
              patches[rttiMap[k]] = state.contractFields[k];
            }
          });
          if (api && api.post) api.post({ cmd: 'enemyInspectSave', relPath: state.contractRelPath, patches: patches });
        });
      }

      /* Composer tab events */
      Array.prototype.forEach.call(el.querySelectorAll('[data-cmode]'), function (btn) {
        btn.addEventListener('click', function () {
          state.comp.creationMode = btn.getAttribute('data-cmode') || 'kitbash';
          render();
        });
      });

      var syncCompFields = function (rerenderFull) {
        var c = state.comp;
        if (q('#wbmd6-c-name')) c.displayName = q('#wbmd6-c-name').value;
        if (q('#wbmd6-c-chassis')) c.chassis = q('#wbmd6-c-chassis').value;
        if (q('#wbmd6-c-mesh')) c.customMeshPath = q('#wbmd6-c-mesh').value.trim();
        if (q('#wbmd6-c-scale')) c.scale = Math.max(0.4, Number(q('#wbmd6-c-scale').value) || 1.0);
        if (q('#wbmd6-c-hp')) c.health = Math.max(50, Number(q('#wbmd6-c-hp').value) || 1000);
        if (q('#wbmd6-c-tint')) c.tintRgb = pickerValToRgb(q('#wbmd6-c-tint').value);
        if (q('#wbmd6-c-gain')) {
          c.emissiveGain = Number(q('#wbmd6-c-gain').value) || 2.0;
          if (q('#wbmd6-c-gain-lbl')) q('#wbmd6-c-gain-lbl').textContent = c.emissiveGain.toFixed(1) + 'x';
        }
        if (q('#wbmd6-p-spd')) c.proj.speed = Number(q('#wbmd6-p-spd').value) || 900;
        if (q('#wbmd6-p-grav')) c.proj.gravity = Number(q('#wbmd6-p-grav').value) || 0;
        if (q('#wbmd6-p-sg-lbl')) q('#wbmd6-p-sg-lbl').textContent = Math.round(c.proj.speed) + 'u/s | g ' + Number(c.proj.gravity).toFixed(2);
        if (q('#wbmd6-p-cnt')) c.proj.burstCount = Math.max(1, Math.min(9, Number(q('#wbmd6-p-cnt').value) || 1));
        if (q('#wbmd6-p-fan')) {
          c.proj.fanDeg = Number(q('#wbmd6-p-fan').value) || 0;
          if (q('#wbmd6-p-fan-lbl')) q('#wbmd6-p-fan-lbl').textContent = Math.round(c.proj.fanDeg) + ' deg';
        }
        if (q('#wbmd6-p-home')) c.proj.homingDeg = Math.max(0, Number(q('#wbmd6-p-home').value) || 0);
        if (q('#wbmd6-p-splash')) c.proj.splashRadius = Math.max(0, Number(q('#wbmd6-p-splash').value) || 0);
        if (q('#wbmd6-p-fx')) c.proj.trailFx = q('#wbmd6-p-fx').value;

        var preview = pushEnemyViewportOverlay();
        var tw = q('#wbmd6-traj-wrap');
        if (tw && !rerenderFull) tw.innerHTML = renderTrajectorySvg(preview);
        if (rerenderFull) render();
      };

      ['#wbmd6-c-name', '#wbmd6-c-chassis', '#wbmd6-c-mesh', '#wbmd6-c-scale', '#wbmd6-c-hp', '#wbmd6-c-tint',
       '#wbmd6-p-cnt', '#wbmd6-p-home', '#wbmd6-p-splash', '#wbmd6-p-fx'].forEach(function (sid) {
        var inp = q(sid);
        if (inp) inp.addEventListener('change', function () { syncCompFields(false); });
      });
      ['#wbmd6-c-gain', '#wbmd6-p-spd', '#wbmd6-p-grav', '#wbmd6-p-fan'].forEach(function (sid) {
        var sl = q(sid);
        if (sl) sl.addEventListener('input', function () { syncCompFields(false); });
      });

      var addAtt = q('#wbmd6-add-att');
      if (addAtt) {
        addAtt.addEventListener('click', function () {
          var role = valOf('wbmd6-att-role') || 'weakpoint';
          var bone = valOf('wbmd6-att-bone') || 'chest';
          var mesh = valOf('wbmd6-att-mesh').trim() || 'props/argent_core_cell';
          var fsm = valOf('wbmd6-att-fsm');
          state.comp.attachments.push({
            id: 'att_' + (++state.attSeq),
            role: role,
            bone: bone,
            mesh: mesh,
            breakable: role === 'weakpoint' || role === 'shield',
            wpHp: 300,
            fsmTrigger: fsm
          });
          state.lastStatus = 'Attached ' + mesh + ' to ' + bone + (fsm ? (' (on break -> ' + fsm + ')') : '') + '.';
          render();
        });
      }

      Array.prototype.forEach.call(el.querySelectorAll('[data-del-att]'), function (btn) {
        btn.addEventListener('click', function () {
          var idx = Number(btn.getAttribute('data-del-att'));
          state.comp.attachments.splice(idx, 1);
          render();
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-bone-role]'), function (inp) {
        inp.addEventListener('change', function () {
          var role = inp.getAttribute('data-bone-role');
          state.boneMap[role] = inp.value.trim() || role;
          pushEnemyViewportOverlay();
        });
      });

      /* Retained MD6 pipeline actions */
      Array.prototype.forEach.call(el.querySelectorAll('[data-open]'), function (lnk) {
        lnk.addEventListener('click', function () {
          var rel = lnk.getAttribute('data-open');
          if (rel && api && api.openFile) api.openFile(rel);
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-del-sock]'), function (btn) {
        btn.addEventListener('click', function () {
          var idx = Number(btn.getAttribute('data-del-sock'));
          var items = (((state.recipe || {}).sockets || {}).items || []).slice();
          items.splice(idx, 1);
          callWb('set_sockets', { sockets: items }, 'Removed socket.');
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-del-ev]'), function (btn) {
        btn.addEventListener('click', function () {
          var idx = Number(btn.getAttribute('data-del-ev'));
          var evs = (((state.recipe || {}).anim_events || {}).events || []).slice().map(function (e) {
            return { anim_alias: e.anim_alias, frame: e.clamped_frame, command: e.command, arg: e.arg };
          });
          evs.splice(idx, 1);
          callWb('author_anim_events', { events: evs }, 'Updated frame events.');
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-act]'), function (btn) {
        btn.addEventListener('click', function () {
          if (state.busy) return;
          var act = btn.getAttribute('data-act');
          if (act === 'ingest_rig') {
            callWb('ingest_rig', { input_path: valOf('wbmd6-src-path'), scale: Number(valOf('wbmd6-src-scale') || 1.0) }, 'Imported skeletal rig.');
          } else if (act === 'fold_joint_budget') {
            callWb('fold_joint_budget', { max_joints: Number(valOf('wbmd6-max-joints') || 248), fold_leaf_helpers: checkedOf('wbmd6-fold-helpers'), enforce_simd_24: checkedOf('wbmd6-simd24') }, 'Updated joint limits.');
          } else if (act === 'add_socket') {
            var sname = valOf('wbmd6-sock-name').trim();
            if (!sname) return;
            var cur = (((state.recipe || {}).sockets || {}).items || []).slice();
            cur.push({ name: sname, joint: valOf('wbmd6-sock-joint').trim() || 'head', origin: parseVec3(valOf('wbmd6-sock-off'), [0, 0, 2]), angles: [0, 0, 0] });
            callWb('set_sockets', { sockets: cur, mirror_snapeditor: true }, 'Added attachment socket.');
          } else if (act === 'set_sockets') {
            callWb('set_sockets', { sockets: (((state.recipe || {}).sockets || {}).items || []), mirror_snapeditor: true }, 'Synced attachment sockets.');
          } else if (act === 'xray_scan') {
            callWb('check_headshot_occlusion', { auto_tune: false }, 'Completed headshot line-of-sight check.');
          } else if (act === 'xray_autotune') {
            callWb('check_headshot_occlusion', { auto_tune: true }, 'Auto-tuned hitboxes for clear headshots.');
          } else if (act === 'author_wounds') {
            callWb('author_wounds', { use_wound_clip: 0, auto_tune_headshot: false }, 'Wrote hit zones and gore volumes.');
          } else if (act === 'build_ragdoll_af') {
            callWb('build_ragdoll_af', { total_mass: Number(valOf('wbmd6-af-mass') || 180) }, 'Generated ragdoll declaration.');
          } else if (act === 'fit_editor_bounds') {
            callWb('fit_editor_bounds', { display_name: valOf('wbmd6-eb-name'), editor_category: valOf('wbmd6-eb-cat'), preview_sfx: valOf('wbmd6-eb-sfx'), padding: Number(valOf('wbmd6-eb-pad') || 0.5) }, 'Updated Toybox display and selection bounds.');
          } else if (act === 'build_animweb') {
            callWb('build_animweb', { pain_policy: valOf('wbmd6-aw-policy'), sync_death_health_ratio: Number(valOf('wbmd6-aw-gk-ratio') || 0.28), strip_eternal_dizzy_fx: checkedOf('wbmd6-aw-strip-dizzy') }, 'Updated animation state graph.');
          } else if (act === 'author_sync_interaction') {
            var dist = Number(valOf('wbmd6-sy-dist') || 72);
            callWb('author_sync_interaction', { auto_align: true, interactions: [{ name: state.actorName + '_gk_front', approach: valOf('wbmd6-sy-app') || 'front', sync_distance: dist, attacker_offset: [dist, 0, 0], victim_yaw_deg: Number(valOf('wbmd6-sy-yaw') || 180) }] }, 'Wrote glory kill sync declaration.');
          } else if (act === 'add_event') {
            var evs = (((state.recipe || {}).anim_events || {}).events || []).slice().map(function (e) {
              return { anim_alias: e.anim_alias, frame: e.clamped_frame, command: e.command, arg: e.arg };
            });
            evs.push({ anim_alias: valOf('wbmd6-ev-alias').trim() || 'idle', frame: Number(valOf('wbmd6-ev-frame') || 0), command: valOf('wbmd6-ev-cmd').trim() || 'ae_sound', arg: valOf('wbmd6-ev-arg').trim() });
            callWb('author_anim_events', { events: evs }, 'Added animation frame event.');
          }
        });
      });
    }

    render();
    refreshActorState();
  }

  window.DfWorkbenches.md6 = { mount: mountMd6Workbench };
  window.DfWorkbenches.actors = window.DfWorkbenches.md6;
})();
