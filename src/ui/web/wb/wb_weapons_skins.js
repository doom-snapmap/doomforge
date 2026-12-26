/* wb_weapons_skins.js -- Custom Weapons & Player Skins Workbench.
 * Pure 7-bit ASCII. Flat hairline .st-section layout layered strictly over studio.css tokens.
 */
(function () {
  'use strict';
  window.DfWorkbenches = window.DfWorkbenches || {};

  var STYLE_ID = 'dfWbWeaponsSkinsStyles';

  function ensureStyles() {
    if (document.getElementById(STYLE_ID)) return;
    var st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = [
      '.df-wbwpn-root { display:flex; flex-direction:column; min-width:0; color:var(--text); }',
      '.df-wbwpn-bar { display:flex; flex-wrap:wrap; align-items:center; gap:6px; }',
      '.df-wbwpn-grid { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:8px 10px; }',
      '.df-wbwpn-field { display:flex; flex-direction:column; gap:3px; min-width:0; }',
      '.df-wbwpn-field label { color:var(--muted); font-size:11px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }',
      '.df-wbwpn-field input, .df-wbwpn-field select { width:100%; height:26px; min-width:0; }',
      '.df-wbwpn-vec3 { display:grid; grid-template-columns:1fr 1fr 1fr; gap:5px; }',
      '.df-wbwpn-readout { font-family:Consolas, "Courier New", monospace; font-size:10.5px; padding:6px 8px; border-left:2px solid var(--border2); background:var(--panel2); color:var(--text); white-space:pre-wrap; line-height:1.4; }',
      '.df-wbwpn-timeline { display:flex; align-items:flex-end; gap:2px; height:44px; padding:4px; background:var(--field); border:1px solid var(--border); border-radius:5px; overflow-x:auto; }',
      '.df-wbwpn-fbar { flex:1 1 6px; min-width:5px; border-radius:2px 2px 0 0; background:var(--accent); }',
      '.df-wbwpn-fbar.floor { background:var(--dangerText); }',
      '.df-wbwpn-fbar.warn { background:var(--warnText); }',
      '.df-wbwpn-fbar.ready { background:var(--ok); }',
      '.df-wbwpn-table-wrap { max-height:190px; overflow-y:auto; border-top:1px solid var(--border); border-bottom:1px solid var(--border); }',
      '.df-wbwpn-actions { display:flex; flex-wrap:wrap; align-items:center; gap:8px; justify-content:flex-end; }'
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

  function mountWorkbench(el, api) {
    if (!el) return;
    ensureStyles();

    var state = {
      mode: 'weapons',
      weaponsList: [],
      currentWeapon: 'custom_rifle',
      weaponRecipe: {
        name: 'custom_rifle',
        label: 'Custom Rifle',
        slot: 'rifle',
        hold_pose: 'rifle',
        weapon_anim_set: 'WEAPONANIM_RIFLE',
        fp_hands_model: 'player/fp_hands.md6',
        fp_hands_attach: 'righthandattach',
        ammo: 'ammo/player/coop/loadout/heavy_assault_rifle_mp_base',
        clip: 30,
        starting_ammo: 120,
        max_ammo: 300,
        fire_interval: 0.12,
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
      currentSkin: 'uac_striker_custom',
      skinRecipe: {
        name: 'uac_striker_custom',
        label: 'UAC Striker Custom',
        description: 'Custom multiplayer and co-op player armor skin',
        skl_path: '',
        first_person: '',
        third_person: '',
        fallback: 'default',
        joint_overrides: {}
      },
      skinInspect: null,
      boneFilter: ''
    };

    var rpcQueue = Promise.resolve();
    function rpc(wbId, action, params) {
      var run = function () {
        if (!api || typeof api.callWorkbench !== 'function') {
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

    function collectWeaponForm() {
      var r = state.weaponRecipe;
      var gv = function (id, defVal) {
        var n = el.querySelector('#' + id);
        return n ? n.value : defVal;
      };
      r.name = gv('wbwSlug', r.name).trim() || 'custom_rifle';
      state.currentWeapon = r.name;
      r.label = gv('wbwLabel', r.label);
      r.slot = gv('wbwSlot', r.slot);
      r.hold_pose = gv('wbwHoldPose', r.hold_pose);
      r.fp_hands_attach = gv('wbwFpAttach', r.fp_hands_attach);
      r.ammo = gv('wbwAmmo', r.ammo).trim() || 'ammo/player/coop/loadout/heavy_assault_rifle_mp_base';
      r.initial_ammo_decl = r.ammo;
      r.clip = Math.max(1, parseInt(gv('wbwClip', r.clip), 10) || 30);
      r.starting_ammo = Math.max(0, parseInt(gv('wbwStartAmmo', r.starting_ammo), 10) || 90);
      r.max_ammo = Math.min(300, Math.max(r.clip, parseInt(gv('wbwMaxAmmo', r.max_ammo), 10) || 300));
      r.fire_interval = Math.max(0.01, parseFloat(gv('wbwFireInt', r.fire_interval)) || 0.12);
      r.skl_path = gv('wbwSklPath', r.skl_path).trim();
      r.ads_anim = gv('wbwAdsAnim', r.ads_anim).trim();
      r.sight_tag = gv('wbwSightTag', r.sight_tag).trim() || 'tag_sight';
      r.eye_relief_x = parseFloat(gv('wbwEyeRelief', r.eye_relief_x));
      if (!isFinite(r.eye_relief_x)) r.eye_relief_x = 12.0;
      r.bringup_anim = gv('wbwBringupAnim', r.bringup_anim).trim();
      r.muzzle_joint = gv('wbwMuzzleTag', r.muzzle_joint).trim() || 'tag_flash';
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
      r.name = gv('wbsSlug', r.name).trim() || 'uac_striker_custom';
      state.currentSkin = r.name;
      r.label = gv('wbsLabel', r.label);
      r.description = gv('wbsDesc', r.description);
      r.skl_path = gv('wbsSklPath', r.skl_path).trim();
      r.first_person = gv('wbsFpPath', r.first_person).trim();
      r.third_person = gv('wbsTpPath', r.third_person).trim();
      r.fallback = gv('wbsFallback', r.fallback);
      return r;
    }

    async function loadWeaponData(slug) {
      var target = slug || state.currentWeapon || 'custom_rifle';
      var listResp = await rpc('weapons', 'list_weapons', {});
      if (listResp && listResp.ok && listResp.data && Array.isArray(listResp.data.weapons)) {
        state.weaponsList = listResp.data.weapons;
        if (!slug && state.weaponsList.length > 0) {
          target = state.weaponsList[0].name || target;
        }
      }
      var insp = await rpc('weapons', 'inspect_weapon', { name: target });
      if (insp && insp.ok && insp.data && insp.data.recipe) {
        state.currentWeapon = insp.data.name || target;
        state.weaponRecipe = insp.data.recipe;
      }
      render();
    }

    async function loadSkinData(slug) {
      var target = slug || state.currentSkin || 'uac_striker_custom';
      var listResp = await rpc('skins', 'list_skins', {});
      if (listResp && listResp.ok && listResp.data && Array.isArray(listResp.data.skins)) {
        state.skinsList = listResp.data.skins;
        if (!slug && state.skinsList.length > 0) {
          target = state.skinsList[0].name || target;
        }
      }
      var insp = await rpc('skins', 'inspect_skin', { name: target });
      if (insp && insp.ok && insp.data) {
        state.currentSkin = insp.data.name || target;
        state.skinInspect = insp.data;
        if (insp.data.recipe) state.skinRecipe = insp.data.recipe;
      }
      render();
    }

    function renderTimelineBars(frames, aimReadyFrame, maxPitch) {
      if (!Array.isArray(frames) || frames.length === 0) {
        return '';
      }
      var bars = frames.map(function (f) {
        var p = Number(f.pitch_deg) || 0;
        var mag = Math.min(90, Math.max(4, Math.abs(p)));
        var hPct = Math.round(14 + (mag / 90) * 84);
        var cls = 'df-wbwpn-fbar';
        if (f.floor_pointing || p < -35) cls += ' floor';
        else if (Math.abs(p) > maxPitch || f.frame < aimReadyFrame) cls += ' warn';
        else cls += ' ready';
        var tip = 'Frame ' + f.frame + ' (' + fmtNum(f.time_ms, 1) + ' ms): ' + fmtNum(p, 1) + ' deg';
        return '<div class="' + cls + '" style="height:' + hPct + '%" title="' + esc(tip) + '"></div>';
      }).join('');
      return '<div class="df-wbwpn-timeline">' + bars + '</div>';
    }

    function renderWeaponMode() {
      var r = state.weaponRecipe;
      var wOpts = state.weaponsList.map(function (w) {
        var sel = w.name === state.currentWeapon ? ' selected' : '';
        return '<option value="' + esc(w.name) + '"' + sel + '>' + esc(w.name) + '</option>';
      }).join('');

      var sx = Array.isArray(r.sight_pos) ? r.sight_pos : [0, 0, 0];
      var adsOff = state.adsResult ? state.adsResult.ads_offset_xyz : r.ads_offset_xyz;
      var adsPyr = state.adsResult ? state.adsResult.ads_angles_pyr : r.ads_angles_pyr;
      var adsRes = state.adsResult ? state.adsResult.residual : (r.ads_residual || 0);

      var pr = state.pitchResult;
      var readyFrame = pr ? pr.aim_ready_frame : (r.aim_ready_frame || 0);
      var readyMs = pr ? pr.aim_ready_ms : (r.aim_ready_ms || 0);

      return [
        '<div class="st-section">',
        '  <div class="df-wbwpn-bar">',
        '    <select id="wbwSelect" style="height:26px;min-width:130px;">' + (wOpts || '<option value="' + esc(r.name) + '">' + esc(r.name) + '</option>') + '</select>',
        '    <input type="text" id="wbwSlug" class="mono" value="' + esc(r.name) + '" placeholder="weapon_name" style="height:26px;width:136px;">',
        '    <button type="button" class="btn st-btn" id="btnWbwLoad">Load</button>',
        '    <button type="button" class="btn st-btn" id="btnWbwOpenDecl">Open Declaration</button>',
        '    <button type="button" class="btn st-btn" id="btnWbwOpenLua">Open Script</button>',
        '  </div>',
        '  <div class="df-wbwpn-grid">',
        '    <div class="df-wbwpn-field"><label for="wbwLabel">Display Name</label><input type="text" id="wbwLabel" value="' + esc(r.label || '') + '"></div>',
        '    <div class="df-wbwpn-field"><label for="wbwHoldPose">3rd-Person Co-op Hold Pose</label>',
        '      <select id="wbwHoldPose">',
        ['rifle', 'pistol', 'shotgun', 'heavy', 'chaingun', 'launcher'].map(function (p) {
          var sel = (r.hold_pose || 'rifle') === p ? ' selected' : '';
          return '<option value="' + p + '"' + sel + '>' + p + '</option>';
        }).join(''),
        '      </select>',
        '    </div>',
        '    <div class="df-wbwpn-field"><label for="wbwSlot">Weapon Slot</label>',
        '      <select id="wbwSlot">',
        ['rifle', 'pistol', 'shotgun', 'double_barrel', 'plasma', 'chaingun', 'rocket', 'gauss', 'bfg'].map(function (s) {
          var sel = (r.slot || 'rifle') === s ? ' selected' : '';
          return '<option value="' + s + '"' + sel + '>' + s + '</option>';
        }).join(''),
        '      </select>',
        '    </div>',
        '    <div class="df-wbwpn-field"><label for="wbwFpAttach">1st-Person Hand Bone</label><input type="text" id="wbwFpAttach" class="mono" value="' + esc(r.fp_hands_attach || 'righthandattach') + '"></div>',
        '  </div>',
        '  <div class="df-wb-toggle-row">',
        '    <span>Show in SnapMap Toybox</span>',
        '    <label class="ti-toggle"><input type="checkbox" class="ti-toggle-input" id="wbwToybox"' + (r.toybox !== false ? ' checked' : '') + '><span class="ti-toggle-track"></span></label>',
        '  </div>',
        '</div>',

        '<div class="st-section">',
        '  <div class="st-section-head"><h3 class="st-section-title">Ammo &amp; Fire Rate</h3></div>',
        '  <div class="df-wbwpn-field"><label for="wbwAmmo">Co-op Compatible Ammo Pool</label>',
        '    <input type="text" id="wbwAmmo" class="mono" list="wbwAmmoPools" value="' + esc(r.ammo || r.initial_ammo_decl || 'ammo/player/coop/loadout/heavy_assault_rifle_mp_base') + '">',
        '    <datalist id="wbwAmmoPools">',
        '      <option value="ammo/player/coop/loadout/heavy_assault_rifle_mp_base"></option>',
        '      <option value="ammo/player/coop/loadout/pistol_mp_base"></option>',
        '      <option value="ammo/player/coop/loadout/combat_shotgun_mp_base"></option>',
        '      <option value="ammo/player/coop/loadout/super_shotgun_mp_base"></option>',
        '      <option value="ammo/player/coop/loadout/plasma_rifle_mp_base"></option>',
        '      <option value="ammo/player/coop/loadout/chaingun_mp_base"></option>',
        '      <option value="ammo/player/coop/loadout/gauss_rifle_mp_base"></option>',
        '      <option value="ammo/player/coop/loadout/rocket_launcher_mp_base"></option>',
        '      <option value="ammo/player/coop/loadout/bfg_mp_base"></option>',
        '    </datalist>',
        '  </div>',
        '  <div class="df-wbwpn-grid">',
        '    <div class="df-wbwpn-field"><label>Magazine / Starting / Max Reserve</label>',
        '      <div class="df-wbwpn-vec3">',
        '        <input type="number" min="1" max="999" id="wbwClip" value="' + esc(r.clip || 30) + '" title="Magazine size">',
        '        <input type="number" min="0" max="300" id="wbwStartAmmo" value="' + esc(r.starting_ammo !== undefined ? r.starting_ammo : 120) + '" title="Starting ammo">',
        '        <input type="number" min="1" max="300" id="wbwMaxAmmo" value="' + esc(r.max_ammo || 300) + '" title="Max reserve">',
        '      </div>',
        '    </div>',
        '    <div class="df-wbwpn-field"><label for="wbwFireInt">Fire Interval (seconds)</label><input type="number" step="0.01" min="0.01" id="wbwFireInt" value="' + esc(r.fire_interval || 0.12) + '"></div>',
        '  </div>',
        '</div>',

        '<div class="st-section">',
        '  <div class="st-section-head">',
        '    <h3 class="st-section-title">Iron-Sight Alignment &amp; Equip Readiness</h3>',
        '    <button type="button" class="btn st-btn small" id="btnWbwSolveAds">Align Sights</button>',
        '  </div>',
        '  <div class="df-wbwpn-grid">',
        '    <div class="df-wbwpn-field"><label for="wbwSklPath">Weapon Skeleton</label><input type="text" id="wbwSklPath" class="mono" value="' + esc(r.skl_path || '') + '" placeholder="meshes/weapon.bmd6skl"></div>',
        '    <div class="df-wbwpn-field"><label for="wbwAdsAnim">Aim Pose Clip</label><input type="text" id="wbwAdsAnim" class="mono" value="' + esc(r.ads_anim || '') + '" placeholder="animations/weapon_ads.bmd6anim"></div>',
        '    <div class="df-wbwpn-field"><label for="wbwSightTag">Sight Socket &amp; Eye Relief</label>',
        '      <div style="display:grid;grid-template-columns:1.3fr 0.7fr;gap:4px;">',
        '        <input type="text" id="wbwSightTag" class="mono" value="' + esc(r.sight_tag || 'tag_sight') + '">',
        '        <input type="number" step="0.5" id="wbwEyeRelief" value="' + esc(r.eye_relief_x !== undefined ? r.eye_relief_x : 12.0) + '">',
        '      </div>',
        '    </div>',
        '    <div class="df-wbwpn-field"><label>Sight Offset (X, Y, Z)</label>',
        '      <div class="df-wbwpn-vec3">',
        '        <input type="number" step="0.05" id="wbwSightX" value="' + esc(sx[0] || 0) + '">',
        '        <input type="number" step="0.05" id="wbwSightY" value="' + esc(sx[1] || 0) + '">',
        '        <input type="number" step="0.05" id="wbwSightZ" value="' + esc(sx[2] || 0) + '">',
        '      </div>',
        '    </div>',
        '  </div>',
        '  <input type="hidden" id="wbwSightP" value="0"><input type="hidden" id="wbwSightYaw" value="0"><input type="hidden" id="wbwSightR" value="0">',
        '  <div class="df-wbwpn-readout">Centered ADS Offset: ' + esc(fmtVec(adsOff, 3)) + '  |  Angles: ' + esc(fmtVec(adsPyr, 2)) + ' deg (err ' + esc(fmtNum(adsRes, 5)) + ')</div>',
        '  <div class="df-wbwpn-grid">',
        '    <div class="df-wbwpn-field"><label for="wbwBringupAnim">Equip Animation Clip</label><input type="text" id="wbwBringupAnim" class="mono" value="' + esc(r.bringup_anim || '') + '" placeholder="animations/weapon_bringup.bmd6anim"></div>',
        '    <div class="df-wbwpn-field"><label for="wbwMuzzleTag">Muzzle Socket &amp; Max Pitch</label>',
        '      <div style="display:grid;grid-template-columns:1.3fr 0.7fr;gap:4px;">',
        '        <input type="text" id="wbwMuzzleTag" class="mono" value="' + esc(r.muzzle_joint || 'tag_flash') + '">',
        '        <input type="number" step="0.5" id="wbwMaxPitch" value="' + esc(r.max_pitch_deg !== undefined ? r.max_pitch_deg : 10.0) + '">',
        '      </div>',
        '    </div>',
        '  </div>',
        renderTimelineBars(pr ? pr.frames : null, readyFrame, r.max_pitch_deg || 10.0),
        '  <div class="df-wbwpn-bar">',
        '    <span class="st-note">First fire ready at frame ' + esc(readyFrame) + ' (' + esc(fmtNum(readyMs, 0)) + ' ms)</span>',
        '    <button type="button" class="btn st-btn small" id="btnWbwSolvePitch" style="margin-left:auto;">Check Equip Timing</button>',
        '  </div>',
        '</div>',

        '<div class="st-section">',
        '  <div class="df-wbwpn-actions">',
        '    <button type="button" class="btn st-btn" id="btnWbwSave">Save Recipe</button>',
        '    <button type="button" class="btn st-btn primary" id="btnWbwCook">Cook Weapon</button>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function renderSkinMode() {
      var r = state.skinRecipe;
      var si = state.skinInspect;
      var sOpts = state.skinsList.map(function (s) {
        var sel = s.name === state.currentSkin ? ' selected' : '';
        return '<option value="' + esc(s.name) + '"' + sel + '>' + esc(s.name) + '</option>';
      }).join('');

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
          var sel = cj.name === curTarget ? ' selected' : '';
          return '<option value="' + esc(cj.name) + '"' + sel + '>' + esc(cj.name) + '</option>';
        }).join('');
        return '<tr>' +
          '<td class="mono">' + esc(m.source_joint) + '</td>' +
          '<td class="muted">' + esc(m.region || m.match_kind || '') + '</td>' +
          '<td><select class="wbs-joint-ov" data-src="' + esc(m.source_joint) + '">' + optList + '</select></td>' +
          '</tr>';
      }).join('');

      return [
        '<div class="st-section">',
        '  <div class="df-wbwpn-bar">',
        '    <select id="wbsSelect" style="height:26px;min-width:130px;">' + (sOpts || '<option value="' + esc(r.name) + '">' + esc(r.name) + '</option>') + '</select>',
        '    <input type="text" id="wbsSlug" class="mono" value="' + esc(r.name) + '" placeholder="skin_name" style="height:26px;width:140px;">',
        '    <button type="button" class="btn st-btn" id="btnWbsLoad">Load</button>',
        '    <button type="button" class="btn st-btn" id="btnWbsOpenDecl">Open Declaration</button>',
        '  </div>',
        '  <div class="df-wbwpn-grid">',
        '    <div class="df-wbwpn-field"><label for="wbsLabel">Display Name</label><input type="text" id="wbsLabel" value="' + esc(r.label || '') + '"></div>',
        '    <div class="df-wbwpn-field"><label for="wbsFallback">Base Armor Fallback</label>',
        '      <select id="wbsFallback">',
        ['default', 'bare_hands', 'praetor'].map(function (fb) {
          var sel = (r.fallback || 'default') === fb ? ' selected' : '';
          return '<option value="' + fb + '"' + sel + '>' + fb + '</option>';
        }).join(''),
        '      </select>',
        '    </div>',
        '    <div class="df-wbwpn-field"><label for="wbsSklPath">Source Skeleton</label><input type="text" id="wbsSklPath" class="mono" value="' + esc(r.skl_path || '') + '" placeholder="meshes/skins/custom.bmd6skl"></div>',
        '    <div class="df-wbwpn-field"><label for="wbsDesc">Description</label><input type="text" id="wbsDesc" value="' + esc(r.description || '') + '"></div>',
        '    <div class="df-wbwpn-field"><label for="wbsFpPath">1st-Person Hands Mesh</label><input type="text" id="wbsFpPath" class="mono" value="' + esc(r.first_person || '') + '" placeholder="Optional override"></div>',
        '    <div class="df-wbwpn-field"><label for="wbsTpPath">3rd-Person Body Mesh</label><input type="text" id="wbsTpPath" class="mono" value="' + esc(r.third_person || '') + '" placeholder="Auto-generated"></div>',
        '  </div>',
        '</div>',

        '<div class="st-section">',
        '  <div class="st-section-head">',
        '    <h3 class="st-section-title">Player Skeleton Mapping (' + esc(mappedCount + '/' + srcCount) + ' bones)</h3>',
        '    <div class="st-section-actions">',
        '      <button type="button" class="btn st-btn small" id="btnWbsClearOv">Reset</button>',
        '      <button type="button" class="btn st-btn small" id="btnWbsRemap">Auto-Map Bones</button>',
        '    </div>',
        '  </div>',
        '  <input type="text" id="wbsBoneFilter" value="' + esc(state.boneFilter) + '" placeholder="Filter bone names..." style="height:26px;">',
        '  <div class="df-wbwpn-table-wrap">',
        '    <table class="df-flat-table">',
        '      <thead><tr><th>Source Bone</th><th>Region</th><th>Target Player Bone</th></tr></thead>',
        '      <tbody>' + (rowsHtml || '<tr><td colspan="3" class="muted">Click Load or Auto-Map Bones to inspect bone bindings.</td></tr>') + '</tbody>',
        '    </table>',
        '  </div>',
        '</div>',

        '<div class="st-section">',
        '  <div class="df-wbwpn-actions">',
        '    <button type="button" class="btn st-btn" id="btnWbsSave">Save Recipe</button>',
        '    <button type="button" class="btn st-btn primary" id="btnWbsCook">Cook Skin</button>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function bindEvents() {
      var tabWpn = el.querySelector('#btnModeWeapons');
      var tabSkn = el.querySelector('#btnModeSkins');
      if (tabWpn) tabWpn.addEventListener('click', function () { state.mode = 'weapons'; loadWeaponData(state.currentWeapon); });
      if (tabSkn) tabSkn.addEventListener('click', function () { state.mode = 'skins'; loadSkinData(state.currentSkin); });

      if (state.mode === 'weapons') {
        var selW = el.querySelector('#wbwSelect');
        if (selW) selW.addEventListener('change', function () { loadWeaponData(selW.value); });
        var btnLoad = el.querySelector('#btnWbwLoad');
        if (btnLoad) btnLoad.addEventListener('click', function () {
          var sl = el.querySelector('#wbwSlug');
          loadWeaponData(sl ? sl.value.trim() : state.currentWeapon);
        });
        var btnOpenDecl = el.querySelector('#btnWbwOpenDecl');
        if (btnOpenDecl) btnOpenDecl.addEventListener('click', function () {
          collectWeaponForm();
          if (api && api.openFile) api.openFile('entities/' + state.currentWeapon + '.decl');
        });
        var btnOpenLua = el.querySelector('#btnWbwOpenLua');
        if (btnOpenLua) btnOpenLua.addEventListener('click', function () {
          collectWeaponForm();
          if (api && api.openFile) api.openFile('scripts/weapon_' + state.currentWeapon + '.lua');
        });
        var btnSolveAds = el.querySelector('#btnWbwSolveAds');
        if (btnSolveAds) {
          btnSolveAds.addEventListener('click', async function () {
            var rec = collectWeaponForm();
            var p = {
              name: rec.name,
              skl_path: rec.skl_path,
              ads_anim: rec.ads_anim,
              sight_tag: rec.sight_tag,
              eye_relief_x: rec.eye_relief_x
            };
            var sx = parseFloat((el.querySelector('#wbwSightX') || {}).value || '0');
            var sy = parseFloat((el.querySelector('#wbwSightY') || {}).value || '0');
            var sz = parseFloat((el.querySelector('#wbwSightZ') || {}).value || '0');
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
        var btnSolvePitch = el.querySelector('#btnWbwSolvePitch');
        if (btnSolvePitch) {
          btnSolvePitch.addEventListener('click', async function () {
            var rec = collectWeaponForm();
            var res = await rpc('weapons', 'solve_barrel_pitch', {
              name: rec.name,
              skl_path: rec.skl_path,
              bringup_anim: rec.bringup_anim,
              muzzle_tag: rec.muzzle_joint,
              max_pitch_deg: rec.max_pitch_deg
            });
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
        var btnSave = el.querySelector('#btnWbwSave');
        if (btnSave) {
          btnSave.addEventListener('click', async function () {
            var rec = collectWeaponForm();
            var res = await rpc('weapons', 'save_weapon_recipe', { name: rec.name, recipe: rec });
            if (res && res.ok && res.data) {
              if (res.data.recipe) state.weaponRecipe = res.data.recipe;
              toast('Saved weapon recipe.', 'ok');
              await loadWeaponData(rec.name);
            } else {
              toast((res && res.error) || 'Save failed.', 'err');
            }
          });
        }
        var btnCook = el.querySelector('#btnWbwCook');
        if (btnCook) {
          btnCook.addEventListener('click', async function () {
            var rec = collectWeaponForm();
            var res = await rpc('weapons', 'cook_weapon', { name: rec.name, recipe: rec });
            if (res && res.ok && res.data) {
              if (res.data.recipe) state.weaponRecipe = res.data.recipe;
              toast('Cooked weapon ' + rec.name, 'ok');
              if (api && api.requestViewportRefresh) api.requestViewportRefresh();
              await loadWeaponData(rec.name);
            } else {
              toast((res && res.error) || 'Weapon cook failed.', 'err');
            }
          });
        }
      } else {
        var selS = el.querySelector('#wbsSelect');
        if (selS) selS.addEventListener('change', function () { loadSkinData(selS.value); });
        var btnSLoad = el.querySelector('#btnWbsLoad');
        if (btnSLoad) btnSLoad.addEventListener('click', function () {
          var sl = el.querySelector('#wbsSlug');
          loadSkinData(sl ? sl.value.trim() : state.currentSkin);
        });
        var btnSOpen = el.querySelector('#btnWbsOpenDecl');
        if (btnSOpen) btnSOpen.addEventListener('click', function () {
          collectSkinForm();
          if (api && api.openFile) api.openFile('player/skins/' + state.currentSkin + '.decl');
        });
        var filtInput = el.querySelector('#wbsBoneFilter');
        if (filtInput) {
          filtInput.addEventListener('input', function () {
            state.boneFilter = filtInput.value;
            render();
            var nf = el.querySelector('#wbsBoneFilter');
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
        var btnClearOv = el.querySelector('#btnWbsClearOv');
        if (btnClearOv) {
          btnClearOv.addEventListener('click', async function () {
            collectSkinForm();
            state.skinRecipe.joint_overrides = {};
            var res = await rpc('skins', 'remap_skin_joints', {
              name: state.skinRecipe.name,
              skl_path: state.skinRecipe.skl_path,
              joint_overrides: {}
            });
            if (res && res.ok) await loadSkinData(state.skinRecipe.name);
          });
        }
        var btnRemap = el.querySelector('#btnWbsRemap');
        if (btnRemap) {
          btnRemap.addEventListener('click', async function () {
            var rec = collectSkinForm();
            var res = await rpc('skins', 'remap_skin_joints', {
              name: rec.name,
              skl_path: rec.skl_path,
              joint_overrides: rec.joint_overrides || {}
            });
            if (res && res.ok && res.data) {
              toast('Mapped ' + res.data.mapped_joint_count + ' player bones.', 'ok');
              await loadSkinData(rec.name);
            } else {
              toast((res && res.error) || 'Bone mapping failed.', 'err');
            }
          });
        }
        var btnSSave = el.querySelector('#btnWbsSave');
        if (btnSSave) {
          btnSSave.addEventListener('click', async function () {
            var rec = collectSkinForm();
            var res = await rpc('skins', 'save_skin_recipe', { name: rec.name, recipe: rec });
            if (res && res.ok) {
              toast('Saved skin recipe.', 'ok');
              await loadSkinData(rec.name);
            } else {
              toast((res && res.error) || 'Save failed.', 'err');
            }
          });
        }
        var btnSCook = el.querySelector('#btnWbsCook');
        if (btnSCook) {
          btnSCook.addEventListener('click', async function () {
            var rec = collectSkinForm();
            var res = await rpc('skins', 'cook_skin', { name: rec.name, recipe: rec });
            if (res && res.ok && res.data) {
              toast('Cooked player skin ' + rec.name, 'ok');
              if (api && api.requestViewportRefresh) api.requestViewportRefresh();
              await loadSkinData(rec.name);
            } else {
              toast((res && res.error) || 'Skin cook failed.', 'err');
            }
          });
        }
      }
    }

    function render() {
      var isWpn = state.mode === 'weapons';
      el.innerHTML = [
        '<div class="df-wbwpn-root" id="dfWbWpnRoot">',
        '  <div class="df-wbwpn-bar" style="padding-bottom:10px;border-bottom:1px solid var(--border);margin-bottom:10px;">',
        '    <div class="ti-segmented" role="tablist" aria-label="Weapons and Skins mode">',
        '      <button type="button" class="ti-seg-btn' + (isWpn ? ' active' : '') + '" id="btnModeWeapons">Weapons</button>',
        '      <button type="button" class="ti-seg-btn' + (!isWpn ? ' active' : '') + '" id="btnModeSkins">Player Skins</button>',
        '    </div>',
        '  </div>',
        isWpn ? renderWeaponMode() : renderSkinMode(),
        '</div>'
      ].join('\n');
      bindEvents();
    }

    render();
    loadWeaponData(state.currentWeapon);
  }

  window.DfWorkbenches.weapons = { mount: mountWorkbench };
  window.DfWorkbenches.skins = { mount: mountWorkbench };
})();
