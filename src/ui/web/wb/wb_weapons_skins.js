/* wb_weapons_skins.js -- Doomforge 1P/3P Custom Weapon Workbench (fp_hands_mp,
 * Analytical idQuat ADS Iron-Sight Auto-Centering Solver, Equip-to-Fire
 * Barrel-Pitch Timeline Solver, cheatkeep-Safe Co-op Ammo Matrix) and 91-Joint
 * Multiplayer/Co-op Player Skin Workbench.
 * Pure 7-bit ASCII. Layered strictly over Studio CSS custom properties.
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
      '.df-wbwpn-root { display:flex; flex-direction:column; gap:8px; padding:8px 10px; max-height:310px; overflow-y:auto; border-top:1px solid var(--border); background:var(--panel); color:var(--text); font-size:11px; }',
      '.df-wbwpn-topbar { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:6px; padding-bottom:6px; border-bottom:1px solid var(--border); }',
      '.df-wbwpn-modes { display:inline-flex; gap:4px; }',
      '.df-wbwpn-modes .btn.active { background:var(--sel); border-color:var(--accent); color:var(--selText); font-weight:600; }',
      '.df-wbwpn-bar { display:flex; flex-wrap:wrap; align-items:center; gap:5px; }',
      '.df-wbwpn-grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(250px, 1fr)); gap:8px; }',
      '.df-wbwpn-card { border:1px solid var(--border); border-radius:6px; background:var(--panel2); padding:7px 8px; display:flex; flex-direction:column; gap:6px; }',
      '.df-wbwpn-card-head { display:flex; align-items:center; justify-content:space-between; gap:6px; font-weight:600; font-size:11px; color:var(--text); }',
      '.df-wbwpn-row { display:grid; grid-template-columns:108px 1fr; align-items:center; gap:5px; }',
      '.df-wbwpn-row label { color:var(--muted); font-size:10.5px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }',
      '.df-wbwpn-row input[type="text"], .df-wbwpn-row input[type="number"], .df-wbwpn-row select { width:100%; min-width:0; height:22px; font-size:10.5px; padding:1px 5px; background:var(--field); color:var(--text); border:1px solid var(--border); border-radius:4px; }',
      '.df-wbwpn-vec3 { display:grid; grid-template-columns:1fr 1fr 1fr; gap:4px; }',
      '.df-wbwpn-readout { font-family:Consolas, "Courier New", monospace; font-size:10px; padding:5px 6px; border:1px solid var(--border); border-radius:4px; background:var(--field); color:var(--text); white-space:pre-wrap; line-height:1.35; }',
      '.df-wbwpn-timeline { display:flex; align-items:flex-end; gap:2px; height:48px; padding:4px; border:1px solid var(--border); border-radius:4px; background:var(--field); overflow-x:auto; }',
      '.df-wbwpn-fbar { flex:1 1 6px; min-width:5px; border-radius:2px 2px 0 0; background:var(--accent); position:relative; }',
      '.df-wbwpn-fbar.floor { background:var(--dangerText); }',
      '.df-wbwpn-fbar.warn { background:var(--warnText); }',
      '.df-wbwpn-fbar.ready { background:var(--ok); }',
      '.df-wbwpn-table-wrap { max-height:165px; overflow-y:auto; border:1px solid var(--border); border-radius:4px; background:var(--field); }',
      '.df-wbwpn-table { width:100%; border-collapse:collapse; font-size:10.5px; }',
      '.df-wbwpn-table th, .df-wbwpn-table td { padding:3px 6px; border-bottom:1px solid var(--border); text-align:left; }',
      '.df-wbwpn-table th { position:sticky; top:0; background:var(--panel); color:var(--muted); font-weight:600; z-index:1; }',
      '.df-wbwpn-table select { width:100%; height:20px; font-size:10px; background:var(--panel2); color:var(--text); border:1px solid var(--border); border-radius:3px; }',
      '.df-wbwpn-mono { font-family:Consolas, "Courier New", monospace; }',
      '.df-wbwpn-actions { display:flex; flex-wrap:wrap; align-items:center; gap:5px; justify-content:flex-end; }'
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
      busy: false,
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
        description: 'Custom 91-joint MP/Co-op player skin',
        skl_path: '',
        first_person: '',
        third_person: '',
        fallback: 'default',
        joint_overrides: {}
      },
      skinInspect: null,
      boneFilter: ''
    };

    /* Serialize RPC calls sequentially so ide_app.js waitForKind('workbenchResult') never races */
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
        return '<div class="hint">Run Barrel-Pitch Timeline Solver on a .bmd6skl + bringup .bmd6anim clip to inspect per-frame muzzle pitch.</div>';
      }
      var bars = frames.map(function (f) {
        var p = Number(f.pitch_deg) || 0;
        var mag = Math.min(90, Math.max(4, Math.abs(p)));
        var hPct = Math.round(14 + (mag / 90) * 84);
        var cls = 'df-wbwpn-fbar';
        if (f.floor_pointing || p < -35) cls += ' floor';
        else if (Math.abs(p) > maxPitch || f.frame < aimReadyFrame) cls += ' warn';
        else cls += ' ready';
        var tip = 'Frame ' + f.frame + ' (' + fmtNum(f.time_ms, 1) + ' ms): pitch ' + fmtNum(p, 1) + ' deg';
        return '<div class="' + cls + '" style="height:' + hPct + '%" title="' + esc(tip) + '"></div>';
      }).join('');
      return '<div class="df-wbwpn-timeline">' + bars + '</div>';
    }

    function renderWeaponMode() {
      var r = state.weaponRecipe;
      var wOpts = state.weaponsList.map(function (w) {
        var sel = w.name === state.currentWeapon ? ' selected' : '';
        return '<option value="' + esc(w.name) + '"' + sel + '>' + esc(w.name) + ' (' + esc(w.hold_pose || 'rifle') + ')</option>';
      }).join('');

      var sx = Array.isArray(r.sight_pos) ? r.sight_pos : [0, 0, 0];
      var adsOff = state.adsResult ? state.adsResult.ads_offset_xyz : r.ads_offset_xyz;
      var adsPyr = state.adsResult ? state.adsResult.ads_angles_pyr : r.ads_angles_pyr;
      var adsQuat = state.adsResult ? state.adsResult.ads_quat : (r.ads_quat || [0, 0, 0, 1]);
      var adsRes = state.adsResult ? state.adsResult.residual : (r.ads_residual || 0);

      var pr = state.pitchResult;
      var readyFrame = pr ? pr.aim_ready_frame : (r.aim_ready_frame || 0);
      var readyMs = pr ? pr.aim_ready_ms : (r.aim_ready_ms || 0);
      var minPitch = pr ? pr.min_pitch_deg : (r.min_bringup_pitch_deg || 0);
      var floorFrames = pr ? pr.floor_hazard_frames : 0;

      return [
        '<div class="df-wbwpn-bar">',
        '  <span class="muted">Weapon:</span>',
        '  <select id="wbwSelect" style="height:23px;min-width:140px;">' + (wOpts || '<option value="' + esc(r.name) + '">' + esc(r.name) + '</option>') + '</select>',
        '  <input type="text" id="wbwSlug" value="' + esc(r.name) + '" placeholder="weapon_slug" style="height:23px;width:130px;">',
        '  <button type="button" class="btn st-btn small" id="btnWbwLoad">Inspect</button>',
        '  <button type="button" class="btn st-btn small" id="btnWbwOpenDecl">Open .decl</button>',
        '  <button type="button" class="btn st-btn small" id="btnWbwOpenLua">Open .lua</button>',
        '  <span class="spacer" style="flex:1 1 auto;"></span>',
        '  <button type="button" class="btn st-btn small" id="btnWbwSave">Save Recipe</button>',
        '  <button type="button" class="btn st-btn small primary" id="btnWbwCook">1-Click Cook Weapon</button>',
        '</div>',

        '<div class="df-wbwpn-grid">',
        /* Card 1: Analytical idQuat ADS Iron-Sight Auto-Centering */
        '  <div class="df-wbwpn-card">',
        '    <div class="df-wbwpn-card-head">',
        '      <span>1. idQuat ADS Iron-Sight Solver</span>',
        '      <span class="st-pill ok">Residual ' + esc(fmtNum(adsRes, 6)) + '</span>',
        '    </div>',
        '    <div class="df-wbwpn-row"><label for="wbwSklPath">Skeleton (.bmd6skl)</label><input type="text" id="wbwSklPath" value="' + esc(r.skl_path || '') + '" placeholder="meshes/wpn.bmd6skl"></div>',
        '    <div class="df-wbwpn-row"><label for="wbwAdsAnim">Idle/ADS (.bmd6anim)</label><input type="text" id="wbwAdsAnim" value="' + esc(r.ads_anim || '') + '" placeholder="animations/wpn_ads.bmd6anim"></div>',
        '    <div class="df-wbwpn-row"><label for="wbwSightTag">Sight Tag / Eye X</label>',
        '      <div style="display:grid;grid-template-columns:1.3fr 0.7fr;gap:4px;">',
        '        <input type="text" id="wbwSightTag" value="' + esc(r.sight_tag || 'tag_sight') + '" placeholder="tag_sight">',
        '        <input type="number" step="0.5" id="wbwEyeRelief" value="' + esc(r.eye_relief_x !== undefined ? r.eye_relief_x : 12.0) + '" title="Camera eye-relief X">',
        '      </div>',
        '    </div>',
        '    <div class="df-wbwpn-row"><label>Sight Pos (X,Y,Z)</label>',
        '      <div class="df-wbwpn-vec3">',
        '        <input type="number" step="0.05" id="wbwSightX" value="' + esc(sx[0] || 0) + '" placeholder="X">',
        '        <input type="number" step="0.05" id="wbwSightY" value="' + esc(sx[1] || 0) + '" placeholder="Y">',
        '        <input type="number" step="0.05" id="wbwSightZ" value="' + esc(sx[2] || 0) + '" placeholder="Z">',
        '      </div>',
        '    </div>',
        '    <div class="df-wbwpn-row"><label>Sight PYR (deg)</label>',
        '      <div class="df-wbwpn-vec3">',
        '        <input type="number" step="0.1" id="wbwSightP" value="0" placeholder="Pitch">',
        '        <input type="number" step="0.1" id="wbwSightYaw" value="0" placeholder="Yaw">',
        '        <input type="number" step="0.1" id="wbwSightR" value="0" placeholder="Roll">',
        '      </div>',
        '    </div>',
        '    <div class="df-wbwpn-readout">ADS Offset XYZ : ' + esc(fmtVec(adsOff, 4)) + '\nADS Angles PYR : ' + esc(fmtVec(adsPyr, 4)) + ' deg\nADS idQuat     : ' + esc(fmtVec(adsQuat, 5)) + '</div>',
        '    <div class="df-wbwpn-actions">',
        '      <button type="button" class="btn st-btn small primary" id="btnWbwSolveAds">1-Click Auto-Center ADS Sight</button>',
        '    </div>',
        '  </div>',

        /* Card 2: Equip-to-Fire Barrel-Pitch Timeline Solver */
        '  <div class="df-wbwpn-card">',
        '    <div class="df-wbwpn-card-head">',
        '      <span>2. Barrel-Pitch Equip Timeline</span>',
        '      <span class="st-pill ' + (floorFrames > 0 ? 'warn' : 'ok') + '">Ready f' + esc(readyFrame) + ' (' + esc(fmtNum(readyMs, 0)) + ' ms)</span>',
        '    </div>',
        '    <div class="df-wbwpn-row"><label for="wbwBringupAnim">Bringup (.bmd6anim)</label><input type="text" id="wbwBringupAnim" value="' + esc(r.bringup_anim || '') + '" placeholder="animations/wpn_bringup.bmd6anim"></div>',
        '    <div class="df-wbwpn-row"><label for="wbwMuzzleTag">Muzzle Tag / Max deg</label>',
        '      <div style="display:grid;grid-template-columns:1.3fr 0.7fr;gap:4px;">',
        '        <input type="text" id="wbwMuzzleTag" value="' + esc(r.muzzle_joint || 'tag_flash') + '" placeholder="tag_flash">',
        '        <input type="number" step="0.5" id="wbwMaxPitch" value="' + esc(r.max_pitch_deg !== undefined ? r.max_pitch_deg : 10.0) + '" title="Max readiness |pitch_deg|">',
        '      </div>',
        '    </div>',
        renderTimelineBars(pr ? pr.frames : null, readyFrame, r.max_pitch_deg || 10.0),
        '    <div class="df-wbwpn-readout">Min Bringup Pitch : ' + esc(fmtNum(minPitch, 1)) + ' deg | Floor Frames: ' + esc(floorFrames) + '\nAim-Ready Gate    : frame ' + esc(readyFrame) + ' (' + esc(fmtNum(readyMs, 1)) + ' ms)</div>',
        '    <div class="df-wbwpn-actions">',
        '      <button type="button" class="btn st-btn small primary" id="btnWbwSolvePitch">Solve Barrel-Pitch Gate</button>',
        '    </div>',
        '  </div>',

        /* Card 3: cheatkeep Co-op Ammo Matrix & 3P Hold-Pose */
        '  <div class="df-wbwpn-card">',
        '    <div class="df-wbwpn-card-head">',
        '      <span>3. cheatkeep Ammo &amp; 3P Co-op Pose</span>',
        '      <span class="st-pill ok">cheatkeep Safe</span>',
        '    </div>',
        '    <div class="df-wbwpn-row"><label for="wbwLabel">Display Label</label><input type="text" id="wbwLabel" value="' + esc(r.label || '') + '"></div>',
        '    <div class="df-wbwpn-row"><label for="wbwHoldPose">3P Co-op Hold Pose</label>',
        '      <select id="wbwHoldPose">',
        ['rifle', 'pistol', 'shotgun', 'heavy', 'chaingun', 'launcher'].map(function (p) {
          var sel = (r.hold_pose || 'rifle') === p ? ' selected' : '';
          return '<option value="' + p + '"' + sel + '>' + p + ' (WEAPONANIM)</option>';
        }).join(''),
        '      </select>',
        '    </div>',
        '    <div class="df-wbwpn-row"><label for="wbwSlot">Slot / 1P Attach</label>',
        '      <div style="display:grid;grid-template-columns:1fr 1fr;gap:4px;">',
        '        <select id="wbwSlot">',
        ['rifle', 'pistol', 'shotgun', 'double_barrel', 'plasma', 'chaingun', 'rocket', 'gauss', 'bfg'].map(function (s) {
          var sel = (r.slot || 'rifle') === s ? ' selected' : '';
          return '<option value="' + s + '"' + sel + '>' + s + '</option>';
        }).join(''),
        '        </select>',
        '        <input type="text" id="wbwFpAttach" value="' + esc(r.fp_hands_attach || 'righthandattach') + '" title="fp_hands_mp attach bone">',
        '      </div>',
        '    </div>',
        '    <div class="df-wbwpn-row"><label for="wbwAmmo">Co-op Ammo Decl</label>',
        '      <input type="text" id="wbwAmmo" list="wbwAmmoPools" value="' + esc(r.ammo || r.initial_ammo_decl || 'ammo/player/coop/loadout/heavy_assault_rifle_mp_base') + '">',
        '      <datalist id="wbwAmmoPools">',
        '        <option value="ammo/player/coop/loadout/heavy_assault_rifle_mp_base"></option>',
        '        <option value="ammo/player/coop/loadout/pistol_mp_base"></option>',
        '        <option value="ammo/player/coop/loadout/combat_shotgun_mp_base"></option>',
        '        <option value="ammo/player/coop/loadout/super_shotgun_mp_base"></option>',
        '        <option value="ammo/player/coop/loadout/plasma_rifle_mp_base"></option>',
        '        <option value="ammo/player/coop/loadout/chaingun_mp_base"></option>',
        '        <option value="ammo/player/coop/loadout/gauss_rifle_mp_base"></option>',
        '        <option value="ammo/player/coop/loadout/rocket_launcher_mp_base"></option>',
        '        <option value="ammo/player/coop/loadout/bfg_mp_base"></option>',
        '      </datalist>',
        '    </div>',
        '    <div class="df-wbwpn-row"><label>Clip / Start / Max</label>',
        '      <div class="df-wbwpn-vec3">',
        '        <input type="number" min="1" max="999" id="wbwClip" value="' + esc(r.clip || 30) + '" title="Clip size">',
        '        <input type="number" min="0" max="300" id="wbwStartAmmo" value="' + esc(r.starting_ammo !== undefined ? r.starting_ammo : 120) + '" title="Starting ammo">',
        '        <input type="number" min="1" max="300" id="wbwMaxAmmo" value="' + esc(r.max_ammo || 300) + '" title="cheatkeep max reserve (<=300)">',
        '      </div>',
        '    </div>',
        '    <div class="df-wbwpn-row"><label for="wbwFireInt">Fire Interval (s)</label>',
        '      <div style="display:flex;align-items:center;gap:8px;">',
        '        <input type="number" step="0.01" min="0.01" id="wbwFireInt" value="' + esc(r.fire_interval || 0.12) + '" style="flex:1;">',
        '        <label style="display:inline-flex;align-items:center;gap:4px;"><input type="checkbox" id="wbwToybox"' + (r.toybox !== false ? ' checked' : '') + '> Toybox</label>',
        '      </div>',
        '    </div>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function renderSkinMode() {
      var r = state.skinRecipe;
      var si = state.skinInspect;
      var sOpts = state.skinsList.map(function (s) {
        var sel = s.name === state.currentSkin ? ' selected' : '';
        return '<option value="' + esc(s.name) + '"' + sel + '>' + esc(s.name) + ' (' + esc(s.fallback || 'default') + ')</option>';
      }).join('');

      var canonJoints = (si && Array.isArray(si.canonical_joints)) ? si.canonical_joints : [];
      var mappings = (si && Array.isArray(si.joint_mappings)) ? si.joint_mappings : [];
      var filt = (state.boneFilter || '').toLowerCase();

      var parityOk = !si || si.fp_tp_coop_parity_ok !== false;
      var mappedCount = si ? si.mapped_joint_count : 91;
      var srcCount = si ? si.source_joint_count : 91;
      var coreCov = si ? (si.core_covered_count + '/' + si.core_total_count) : '19/19';

      var rowsHtml = mappings.filter(function (m) {
        if (!filt) return true;
        return String(m.source_joint || '').toLowerCase().indexOf(filt) >= 0 ||
               String(m.target_joint || '').toLowerCase().indexOf(filt) >= 0 ||
               String(m.region || '').toLowerCase().indexOf(filt) >= 0;
      }).map(function (m) {
        var curTarget = m.target_joint || '';
        var optList = '<option value="">-- unmapped --</option>' + canonJoints.map(function (cj) {
          var sel = cj.name === curTarget ? ' selected' : '';
          return '<option value="' + esc(cj.name) + '"' + sel + '>[' + cj.index + '] ' + esc(cj.name) + '</option>';
        }).join('');
        return '<tr>' +
          '<td class="df-wbwpn-mono">' + esc(m.source_index) + '</td>' +
          '<td class="df-wbwpn-mono">' + esc(m.source_joint) + '</td>' +
          '<td><span class="st-pill">' + esc(m.match_kind) + '</span></td>' +
          '<td class="muted">' + esc(m.region) + '</td>' +
          '<td><select class="wbs-joint-ov" data-src="' + esc(m.source_joint) + '">' + optList + '</select></td>' +
          '</tr>';
      }).join('');

      return [
        '<div class="df-wbwpn-bar">',
        '  <span class="muted">Player Skin:</span>',
        '  <select id="wbsSelect" style="height:23px;min-width:140px;">' + (sOpts || '<option value="' + esc(r.name) + '">' + esc(r.name) + '</option>') + '</select>',
        '  <input type="text" id="wbsSlug" value="' + esc(r.name) + '" placeholder="skin_id" style="height:23px;width:140px;">',
        '  <button type="button" class="btn st-btn small" id="btnWbsLoad">Inspect</button>',
        '  <button type="button" class="btn st-btn small" id="btnWbsOpenDecl">Open .decl</button>',
        '  <span class="spacer" style="flex:1 1 auto;"></span>',
        '  <button type="button" class="btn st-btn small" id="btnWbsSave">Save Recipe</button>',
        '  <button type="button" class="btn st-btn small primary" id="btnWbsCook">1-Click Cook MP Skin</button>',
        '</div>',

        '<div class="df-wbwpn-grid">',
        '  <div class="df-wbwpn-card">',
        '    <div class="df-wbwpn-card-head">',
        '      <span>1P Hands &amp; 3P Co-op Armor Parity</span>',
        '      <span class="st-pill ' + (parityOk ? 'ok' : 'warn') + '">' + (parityOk ? 'Co-op Parity OK' : 'Rig Check Needed') + '</span>',
        '    </div>',
        '    <div class="df-wbwpn-row"><label for="wbsLabel">Display Name</label><input type="text" id="wbsLabel" value="' + esc(r.label || '') + '"></div>',
        '    <div class="df-wbwpn-row"><label for="wbsDesc">Description</label><input type="text" id="wbsDesc" value="' + esc(r.description || '') + '"></div>',
        '    <div class="df-wbwpn-row"><label for="wbsSklPath">Source (.bmd6skl)</label><input type="text" id="wbsSklPath" value="' + esc(r.skl_path || '') + '" placeholder="meshes/skins/custom.bmd6skl"></div>',
        '    <div class="df-wbwpn-row"><label for="wbsFpPath">1P Hands (md6Def)</label><input type="text" id="wbsFpPath" value="' + esc(r.first_person || '') + '" placeholder="Optional: meshes/skins/fp.md6"></div>',
        '    <div class="df-wbwpn-row"><label for="wbsTpPath">3P Body (entity/md6)</label><input type="text" id="wbsTpPath" value="' + esc(r.third_person || '') + '" placeholder="Auto: entities/skins/<id>_tp"></div>',
        '    <div class="df-wbwpn-row"><label for="wbsFallback">Stock 1P/3P Fallback</label>',
        '      <select id="wbsFallback">',
        ['default', 'bare_hands', 'praetor'].map(function (fb) {
          var sel = (r.fallback || 'default') === fb ? ' selected' : '';
          return '<option value="' + fb + '"' + sel + '>' + fb + '</option>';
        }).join(''),
        '      </select>',
        '    </div>',
        '    <div class="df-wbwpn-readout">Mapped Joints : ' + esc(mappedCount + ' / ' + srcCount) + ' (Core Humanoid: ' + esc(coreCov) + ')\n' + esc(si && si.parity_note ? si.parity_note : 'Canonical 91-joint DOOM 2016 MP player rig ready.') + '</div>',
        '  </div>',

        '  <div class="df-wbwpn-card" style="grid-column: span 1;">',
        '    <div class="df-wbwpn-card-head">',
        '      <span>91-Joint MP Player Rig Bone Remapper</span>',
        '      <button type="button" class="btn st-btn small primary" id="btnWbsRemap">Auto-Remap Aliases</button>',
        '    </div>',
        '    <div class="df-wbwpn-bar">',
        '      <input type="text" id="wbsBoneFilter" value="' + esc(state.boneFilter) + '" placeholder="Filter source/target joint or region..." style="flex:1;height:22px;font-size:10.5px;padding:1px 6px;background:var(--field);color:var(--text);border:1px solid var(--border);border-radius:4px;">',
        '      <button type="button" class="btn st-btn small" id="btnWbsClearOv" title="Clear manual joint overrides">Reset Overrides</button>',
        '    </div>',
        '    <div class="df-wbwpn-table-wrap">',
        '      <table class="df-wbwpn-table">',
        '        <thead><tr><th>#</th><th>Source Bone</th><th>Match</th><th>Region</th><th>Canonical 91-Joint Target</th></tr></thead>',
        '        <tbody>' + (rowsHtml || '<tr><td colspan="5" class="muted">Click Inspect or Auto-Remap Aliases to populate the 91-joint MP mapping table.</td></tr>') + '</tbody>',
        '      </table>',
        '    </div>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function bindEvents() {
      var tabWpn = el.querySelector('#btnModeWeapons');
      var tabSkn = el.querySelector('#btnModeSkins');
      if (tabWpn) {
        tabWpn.addEventListener('click', function () {
          state.mode = 'weapons';
          loadWeaponData(state.currentWeapon);
        });
      }
      if (tabSkn) {
        tabSkn.addEventListener('click', function () {
          state.mode = 'skins';
          loadSkinData(state.currentSkin);
        });
      }

      if (state.mode === 'weapons') {
        var selW = el.querySelector('#wbwSelect');
        if (selW) {
          selW.addEventListener('change', function () {
            loadWeaponData(selW.value);
          });
        }
        var btnLoad = el.querySelector('#btnWbwLoad');
        if (btnLoad) {
          btnLoad.addEventListener('click', function () {
            var sl = el.querySelector('#wbwSlug');
            loadWeaponData(sl ? sl.value.trim() : state.currentWeapon);
          });
        }
        var btnOpenDecl = el.querySelector('#btnWbwOpenDecl');
        if (btnOpenDecl) {
          btnOpenDecl.addEventListener('click', function () {
            collectWeaponForm();
            if (api && api.openFile) api.openFile('entities/' + state.currentWeapon + '.decl');
          });
        }
        var btnOpenLua = el.querySelector('#btnWbwOpenLua');
        if (btnOpenLua) {
          btnOpenLua.addEventListener('click', function () {
            collectWeaponForm();
            if (api && api.openFile) api.openFile('scripts/weapon_' + state.currentWeapon + '.lua');
          });
        }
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
            var sp = parseFloat((el.querySelector('#wbwSightP') || {}).value || '0');
            var syaw = parseFloat((el.querySelector('#wbwSightYaw') || {}).value || '0');
            var sr = parseFloat((el.querySelector('#wbwSightR') || {}).value || '0');
            if (!rec.skl_path || sx !== 0 || sy !== 0 || sz !== 0) {
              p.sight_pos = [sx, sy, sz];
            }
            if (!rec.skl_path || sp !== 0 || syaw !== 0 || sr !== 0) {
              p.sight_angles_pyr = [sp, syaw, sr];
            }
            var res = await rpc('weapons', 'solve_ads_sight', p);
            if (res && res.ok && res.data) {
              state.adsResult = res.data;
              rec.ads_offset_xyz = res.data.ads_offset_xyz || rec.ads_offset_xyz;
              rec.ads_angles_pyr = res.data.ads_angles_pyr || rec.ads_angles_pyr;
              rec.ads_quat = res.data.ads_quat || rec.ads_quat;
              rec.ads_residual = res.data.residual || 0;
              toast('ADS Iron-Sight centered (residual ' + fmtNum(rec.ads_residual, 6) + ')', 'ok');
              render();
            } else {
              toast('ADS solver failed: ' + ((res && res.error) || 'check skeleton or sight transform'), 'error');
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
              rec.min_bringup_pitch_deg = res.data.min_pitch_deg || 0;
              toast('Solved aim_ready_frame = ' + rec.aim_ready_frame + ' (' + fmtNum(rec.aim_ready_ms, 0) + ' ms)', 'ok');
              if (api && api.requestViewportRefresh) api.requestViewportRefresh();
              render();
            } else {
              toast('Barrel-pitch solver failed: ' + ((res && res.error) || 'provide .bmd6skl + bringup .bmd6anim'), 'error');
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
              toast('Saved ' + res.data.recipe_path, 'ok');
              await loadWeaponData(rec.name);
            } else {
              toast('Save failed: ' + ((res && res.error) || 'error'), 'error');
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
              toast('Cooked ' + res.data.decl_path + ' + ' + res.data.lua_path, 'ok');
              if (api && api.openFile) api.openFile(res.data.decl_path);
              if (api && api.requestViewportRefresh) api.requestViewportRefresh();
              await loadWeaponData(rec.name);
            } else {
              toast('Weapon cook failed: ' + ((res && res.error) || 'error'), 'error');
            }
          });
        }
      } else {
        var selS = el.querySelector('#wbsSelect');
        if (selS) {
          selS.addEventListener('change', function () {
            loadSkinData(selS.value);
          });
        }
        var btnSLoad = el.querySelector('#btnWbsLoad');
        if (btnSLoad) {
          btnSLoad.addEventListener('click', function () {
            var sl = el.querySelector('#wbsSlug');
            loadSkinData(sl ? sl.value.trim() : state.currentSkin);
          });
        }
        var btnSOpen = el.querySelector('#btnWbsOpenDecl');
        if (btnSOpen) {
          btnSOpen.addEventListener('click', function () {
            collectSkinForm();
            if (api && api.openFile) api.openFile('player/skins/' + state.currentSkin + '.decl');
          });
        }
        var filtInput = el.querySelector('#wbsBoneFilter');
        if (filtInput) {
          filtInput.addEventListener('input', function () {
            state.boneFilter = filtInput.value;
            render();
            var nf = el.querySelector('#wbsBoneFilter');
            if (nf) {
              nf.focus();
              nf.setSelectionRange(nf.value.length, nf.value.length);
            }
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
              toast('Remapped ' + res.data.mapped_joint_count + '/' + res.data.source_joint_count + ' joints onto 91-joint MP rig', 'ok');
              await loadSkinData(rec.name);
            } else {
              toast('Bone remap failed: ' + ((res && res.error) || 'error'), 'error');
            }
          });
        }
        var btnSSave = el.querySelector('#btnWbsSave');
        if (btnSSave) {
          btnSSave.addEventListener('click', async function () {
            var rec = collectSkinForm();
            var res = await rpc('skins', 'save_skin_recipe', { name: rec.name, recipe: rec });
            if (res && res.ok && res.data) {
              toast('Saved ' + res.data.recipe_path, 'ok');
              await loadSkinData(rec.name);
            } else {
              toast('Save failed: ' + ((res && res.error) || 'error'), 'error');
            }
          });
        }
        var btnSCook = el.querySelector('#btnWbsCook');
        if (btnSCook) {
          btnSCook.addEventListener('click', async function () {
            var rec = collectSkinForm();
            var res = await rpc('skins', 'cook_skin', { name: rec.name, recipe: rec });
            if (res && res.ok && res.data) {
              toast('Cooked ' + res.data.decl_path, 'ok');
              if (api && api.openFile) api.openFile(res.data.decl_path);
              if (api && api.requestViewportRefresh) api.requestViewportRefresh();
              await loadSkinData(rec.name);
            } else {
              toast('Skin cook failed: ' + ((res && res.error) || 'error'), 'error');
            }
          });
        }
      }
    }

    function render() {
      var isWpn = state.mode === 'weapons';
      el.innerHTML = [
        '<div class="df-wbwpn-root" id="dfWbWpnRoot">',
        '  <div class="df-wbwpn-topbar">',
        '    <div class="df-wbwpn-modes" role="tablist" aria-label="Weapons and Skins Mode Switcher">',
        '      <button type="button" class="btn st-btn small' + (isWpn ? ' active' : '') + '" id="btnModeWeapons">Custom Weapons (1P/3P + Solvers)</button>',
        '      <button type="button" class="btn st-btn small' + (!isWpn ? ' active' : '') + '" id="btnModeSkins">MP/Co-op Player Skins (91-Joint Rig)</button>',
        '    </div>',
        '    <span class="st-pill accent">' + (isWpn ? 'fp_hands_mp + idQuat ADS + cheatkeep' : 'mp.md6skl 91-Joint Co-op Parity') + '</span>',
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
