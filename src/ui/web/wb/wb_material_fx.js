/* wb_material_fx.js -- Material/Shader/VT Workbench & FX/Particle/Vector-Field Workbench UI.
 * Owned by p3-wb-material-fx. Pure 7-bit ASCII. Styled strictly with studio.css tokens.
 */
(function () {
  'use strict';

  window.DfWorkbenches = window.DfWorkbenches || {};

  var SHADER_FAMILIES = [
    { id: 'layered', label: 'layered (4-Layer Blend PBR)' },
    { id: 'basicemissive', label: 'basicemissive (HDR Color2 Emissive)' },
    { id: 'skinvmtr', label: 'skinvmtr (Skinned Actor / Weapon)' },
    { id: 'outside', label: 'outside (World / Virtual Texture)' },
    { id: 'particle', label: 'particle (Billboard Sprite)' },
    { id: 'hair', label: 'hair (Alpha-Tested Hair / Fur)' },
    { id: 'ribbon', label: 'ribbon (Trail / Beam Ribbon)' },
    { id: 'modelframes', label: 'modelframes (Animated Mesh Frames)' },
    { id: 'softsurface', label: 'softsurface (Depth-Softened Surface)' },
    { id: 'refraction', label: 'refraction (Screen-Space Distortion)' }
  ];

  var FX_STAGE_TYPES = [
    'FX_PARTICLE',
    'FX_RENDERPARM',
    'FX_LIGHT',
    'FX_SOUND',
    'FX_MODEL',
    'FX_RIBBON',
    'FX_DECAL',
    'FX_FLARE',
    'FX_HURT_TRIGGER'
  ];

  var FGA_PRESETS = [
    { id: 'vortex', label: 'vortex (Tangential Cyclone + Lift)' },
    { id: 'curl_turbulence', label: 'curl_turbulence (Divergence-Free Curl)' },
    { id: 'radial_burst', label: 'radial_burst (Outward Shockwave)' },
    { id: 'updraft_column', label: 'updraft_column (Thermal Plume)' },
    { id: 'directional_wind', label: 'directional_wind (Shear Gusts)' }
  ];

  /* Serialize workbenchAction RPC calls so waitForKind('workbenchResult') never races. */
  var rpcChain = Promise.resolve();
  function callWbSerial(api, wbId, action, params) {
    var run = function () {
      return api.callWorkbench(wbId, action, params || {});
    };
    var next = rpcChain.then(run, run);
    rpcChain = next.then(function () {}, function () {});
    return next;
  }

  function escHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function ensureStyles() {
    if (document.getElementById('df-wbmf-styles')) return;
    var st = document.createElement('style');
    st.id = 'df-wbmf-styles';
    st.textContent = [
      '.wbmf-root { display:flex; flex-direction:column; gap:6px; max-height:265px; overflow-y:auto; padding:6px 8px; border:1px solid var(--border); border-radius:6px; background:var(--panel2); }',
      '.wbmf-bar { display:flex; align-items:center; gap:6px; flex-wrap:wrap; }',
      '.wbmf-bar select { min-width:140px; flex:1 1 140px; height:24px; font-size:11px; }',
      '.wbmf-grid { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:5px 8px; }',
      '.wbmf-grid-3 { display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:5px 6px; }',
      '.wbmf-grid-4 { display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:4px 6px; }',
      '.wbmf-field { display:flex; flex-direction:column; gap:2px; min-width:0; }',
      '.wbmf-field.span2 { grid-column:span 2; }',
      '.wbmf-field label { font-size:10px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }',
      '.wbmf-field input[type=text], .wbmf-field input[type=number], .wbmf-field select { width:100%; height:23px; font-size:11px; padding:1px 6px; }',
      '.wbmf-checks { display:flex; flex-wrap:wrap; gap:8px 12px; align-items:center; padding:2px 0; font-size:11px; }',
      '.wbmf-checks label { display:inline-flex; align-items:center; gap:4px; cursor:pointer; color:var(--text); }',
      '.wbmf-section { border:1px solid var(--border); border-radius:5px; background:var(--panel); padding:6px; display:flex; flex-direction:column; gap:5px; }',
      '.wbmf-sec-head { display:flex; align-items:center; justify-content:space-between; gap:6px; font-size:10.5px; font-weight:600; color:var(--text); }',
      '.wbmf-stage-row { display:grid; grid-template-columns:118px minmax(80px,1fr) 56px 56px auto; gap:4px; align-items:center; }',
      '.wbmf-stage-row select, .wbmf-stage-row input { height:22px; font-size:10.5px; padding:1px 4px; min-width:0; }',
      '.wbmf-muted { font-size:10px; color:var(--muted); }',
      '.wbmf-actions { display:flex; align-items:center; justify-content:flex-end; gap:6px; flex-wrap:wrap; padding-top:2px; }'
    ].join('\n');
    document.head.appendChild(st);
  }

  function numVal(el, fallback) {
    if (!el) return fallback;
    var n = parseFloat(el.value);
    return isFinite(n) ? n : fallback;
  }

  /* =========================================================================
   * Workbench 1: Material, Shader (.rp) & Virtual-Texture Baker ('material')
   * ========================================================================= */

  function mountMaterialWorkbench(el, api) {
    if (!el) return;
    ensureStyles();

    if (!api || !api.getModDir || !api.getModDir()) {
      el.innerHTML =
        '<div class="wbmf-root">' +
          '<div class="wbmf-bar">' +
            '<strong>Material &amp; VT Baker</strong>' +
            '<span class="wbmf-muted">Open or initialize a mod project to author materials and bake .mega2 virtual textures.</span>' +
          '</div>' +
        '</div>';
      return;
    }

    var famOpts = SHADER_FAMILIES.map(function (f) {
      return '<option value="' + escHtml(f.id) + '">' + escHtml(f.label) + '</option>';
    }).join('');

    el.innerHTML =
      '<div class="wbmf-root" data-wb="material">' +
        '<div class="wbmf-bar">' +
          '<strong style="font-size:11px;">Material &amp; VT</strong>' +
          '<select id="wbmfMatSelect" title="Materials in project"><option value="">(New Material)</option></select>' +
          '<button type="button" class="btn st-btn small" id="wbmfMatNewBtn">New</button>' +
          '<button type="button" class="btn st-btn small" id="wbmfMatOpenBtn">Open .decl</button>' +
          '<span class="st-pill" id="wbmfMatBadge">layered</span>' +
        '</div>' +
        '<div class="wbmf-grid">' +
          '<div class="wbmf-field">' +
            '<label for="wbmfMatName">Material Name</label>' +
            '<input type="text" id="wbmfMatName" placeholder="e.g. marauder_axe" value="custom_surface" />' +
          '</div>' +
          '<div class="wbmf-field">' +
            '<label for="wbmfMatFamily">Shader (.rp) Family</label>' +
            '<select id="wbmfMatFamily">' + famOpts + '</select>' +
          '</div>' +
          '<div class="wbmf-field">' +
            '<label for="wbmfMatAlbedo">Albedo / Cutout PNG or TGA</label>' +
            '<input type="text" id="wbmfMatAlbedo" placeholder="sources/albedo.png" />' +
          '</div>' +
          '<div class="wbmf-field">' +
            '<label for="wbmfMatNormal">Normal Map PNG or TGA</label>' +
            '<input type="text" id="wbmfMatNormal" placeholder="sources/normal.png" />' +
          '</div>' +
          '<div class="wbmf-field">' +
            '<label for="wbmfMatMR">Metallic-Roughness (glTF ORM/MR)</label>' +
            '<input type="text" id="wbmfMatMR" placeholder="sources/orm.png" />' +
          '</div>' +
          '<div class="wbmf-field">' +
            '<label for="wbmfMatMask">Alpha Mask / Light Cookie</label>' +
            '<input type="text" id="wbmfMatMask" placeholder="sources/mask.png" />' +
          '</div>' +
        '</div>' +
        '<div class="wbmf-field">' +
          '<label>HDR Emissive color2 (R, G, B, A -- non-zero enforced on basicemissive/particle/ribbon)</label>' +
          '<div class="wbmf-grid-4">' +
            '<input type="number" id="wbmfMatC2R" step="0.1" value="1.5" title="color2.r" />' +
            '<input type="number" id="wbmfMatC2G" step="0.1" value="1.2" title="color2.g" />' +
            '<input type="number" id="wbmfMatC2B" step="0.1" value="1.0" title="color2.b" />' +
            '<input type="number" id="wbmfMatC2A" step="0.1" value="1.0" title="color2.a" />' +
          '</div>' +
        '</div>' +
        '<div class="wbmf-grid">' +
          '<div class="wbmf-field">' +
            '<label for="wbmfMatVideo">Bink2 videoMap (.bk2) Stage</label>' +
            '<div style="display:flex;gap:4px;">' +
              '<input type="text" id="wbmfMatVideo" placeholder="video/uac/feed.bk2" />' +
              '<select id="wbmfMatVideoMode" style="width:74px;flex:none;">' +
                '<option value="loop">loop</option>' +
                '<option value="clamp">clamp</option>' +
              '</select>' +
            '</div>' +
          '</div>' +
          '<div class="wbmf-field">' +
            '<label for="wbmfMatFga">Light Atlas / .fga Binding</label>' +
            '<input type="text" id="wbmfMatFga" placeholder="lights/gaus or .studio/sources/vectorfields/v.fga" />' +
          '</div>' +
        '</div>' +
        '<div class="wbmf-checks">' +
          '<label><input type="checkbox" id="wbmfMatFlipY" /> Flip DirectX Normal Y</label>' +
          '<label><input type="checkbox" id="wbmfMatAlpha" /> Alphatest (auto on cutout cards)</label>' +
          '<label><input type="checkbox" id="wbmfMatTwoSided" /> Two-Sided</label>' +
          '<label><input type="checkbox" id="wbmfMatVT" /> 1-Click Bake VT (.vmtr + .mega2)</label>' +
        '</div>' +
        '<div class="wbmf-actions">' +
          '<span class="wbmf-muted" id="wbmfMatStatus" style="margin-right:auto;">CST comments &amp; hand edits preserved on re-cook.</span>' +
          '<button type="button" class="btn st-btn small" id="wbmfMatSaveBtn">Save Recipe</button>' +
          '<button type="button" class="btn st-btn primary small" id="wbmfMatCookBtn">Cook Material &amp; VT</button>' +
        '</div>' +
      '</div>';

    var q = function (sel) { return el.querySelector(sel); };
    var selMat = q('#wbmfMatSelect');
    var inName = q('#wbmfMatName');
    var selFam = q('#wbmfMatFamily');
    var inAlbedo = q('#wbmfMatAlbedo');
    var inNormal = q('#wbmfMatNormal');
    var inMR = q('#wbmfMatMR');
    var inMask = q('#wbmfMatMask');
    var inC2R = q('#wbmfMatC2R');
    var inC2G = q('#wbmfMatC2G');
    var inC2B = q('#wbmfMatC2B');
    var inC2A = q('#wbmfMatC2A');
    var inVideo = q('#wbmfMatVideo');
    var selVideoMode = q('#wbmfMatVideoMode');
    var inFga = q('#wbmfMatFga');
    var chkFlipY = q('#wbmfMatFlipY');
    var chkAlpha = q('#wbmfMatAlpha');
    var chkTwo = q('#wbmfMatTwoSided');
    var chkVT = q('#wbmfMatVT');
    var badge = q('#wbmfMatBadge');
    var statusEl = q('#wbmfMatStatus');

    function updateBadge() {
      var parts = [selFam.value];
      if (chkVT.checked) parts.push('VT');
      if (chkAlpha.checked) parts.push('alphatest');
      badge.textContent = parts.join(' | ');
    }

    function collectRecipe() {
      var fgaOrLight = (inFga.value || '').trim();
      var rec = {
        name: (inName.value || '').trim(),
        shader_family: selFam.value,
        albedo_source: (inAlbedo.value || '').trim(),
        normal_source: (inNormal.value || '').trim(),
        metallic_roughness_source: (inMR.value || '').trim(),
        alpha_mask_source: (inMask.value || '').trim(),
        flip_normal_y: !!chkFlipY.checked,
        alphatest: !!chkAlpha.checked,
        twosided: !!chkTwo.checked,
        bake_vt: !!chkVT.checked,
        color2: [numVal(inC2R, 1.0), numVal(inC2G, 1.0), numVal(inC2B, 1.0), numVal(inC2A, 1.0)],
        videomap: (inVideo.value || '').trim(),
        video_loop_mode: selVideoMode.value
      };
      if (fgaOrLight) {
        if (fgaOrLight.toLowerCase().indexOf('.fga') >= 0) {
          rec.vectorfield_fga = fgaOrLight;
        } else {
          rec.lightatlas = fgaOrLight;
        }
      }
      return rec;
    }

    function applyInspected(d) {
      if (!d) return;
      inName.value = d.name || '';
      var r = (d.recipe && typeof d.recipe === 'object') ? d.recipe : {};
      selFam.value = r.shader_family || d.shader_family || 'layered';
      inAlbedo.value = r.albedo_source || '';
      inNormal.value = r.normal_source || '';
      inMR.value = r.metallic_roughness_source || '';
      inMask.value = r.alpha_mask_source || '';
      chkFlipY.checked = !!r.flip_normal_y;
      chkAlpha.checked = !!(r.alphatest || d.alphatest);
      chkTwo.checked = !!(r.twosided || d.twosided);
      chkVT.checked = !!(r.bake_vt || d.has_vt);
      var c2 = Array.isArray(r.color2) ? r.color2 : (Array.isArray(d.color2) ? d.color2 : [1.5, 1.2, 1.0, 1.0]);
      inC2R.value = c2[0] != null ? c2[0] : 1.0;
      inC2G.value = c2[1] != null ? c2[1] : 1.0;
      inC2B.value = c2[2] != null ? c2[2] : 1.0;
      inC2A.value = c2[3] != null ? c2[3] : 1.0;
      inVideo.value = r.videomap || d.videomap || '';
      selVideoMode.value = r.video_loop_mode || d.video_loop_mode || 'loop';
      inFga.value = r.vectorfield_fga || d.vectorfield_fga || r.lightatlas || d.lightprojectmap || '';
      updateBadge();
    }

    function refreshCatalog(selectName) {
      return callWbSerial(api, 'material', 'list_materials', {}).then(function (resp) {
        if (!el.isConnected) return;
        if (!resp || !resp.ok || !resp.data) return;
        var list = resp.data.materials || [];
        var cur = selectName || selMat.value;
        var html = '<option value="">(New Material)</option>';
        for (var i = 0; i < list.length; ++i) {
          var m = list[i];
          var tag = m.name + ' [' + (m.shader_family || 'layered') + (m.has_vt ? '+VT' : '') + ']';
          html += '<option value="' + escHtml(m.name) + '"' + (m.name === cur ? ' selected' : '') + '>' + escHtml(tag) + '</option>';
        }
        selMat.innerHTML = html;
      });
    }

    selFam.addEventListener('change', updateBadge);
    chkVT.addEventListener('change', updateBadge);
    chkAlpha.addEventListener('change', updateBadge);

    selMat.addEventListener('change', function () {
      var nm = selMat.value;
      if (!nm) return;
      callWbSerial(api, 'material', 'inspect_material', { name: nm }).then(function (resp) {
        if (!el.isConnected) return;
        if (resp && resp.ok && resp.data) {
          applyInspected(resp.data);
          statusEl.textContent = 'Loaded ' + (resp.data.decl_rel_path || nm);
        }
      });
    });

    q('#wbmfMatNewBtn').addEventListener('click', function () {
      selMat.value = '';
      inName.value = 'new_material';
      selFam.value = 'layered';
      inAlbedo.value = '';
      inNormal.value = '';
      inMR.value = '';
      inMask.value = '';
      inVideo.value = '';
      inFga.value = '';
      chkFlipY.checked = false;
      chkAlpha.checked = false;
      chkTwo.checked = false;
      chkVT.checked = false;
      updateBadge();
      inName.focus();
    });

    q('#wbmfMatOpenBtn').addEventListener('click', function () {
      var nm = (selMat.value || inName.value || '').trim();
      if (!nm) return;
      api.openFile('materials/' + nm + '.decl');
    });

    q('#wbmfMatSaveBtn').addEventListener('click', function () {
      var rec = collectRecipe();
      if (!rec.name) {
        api.toast('Enter a material name first.', 'err');
        return;
      }
      statusEl.textContent = 'Saving recipe...';
      callWbSerial(api, 'material', 'save_material_recipe', rec).then(function (resp) {
        if (!el.isConnected) return;
        if (!resp || !resp.ok) {
          var msg = (resp && (resp.error || (resp.data && resp.data.error))) || 'Save failed';
          statusEl.textContent = msg;
          api.toast(msg, 'err');
          return;
        }
        var d = resp.data || {};
        statusEl.textContent = 'Saved ' + (d.recipe_rel_path || rec.name);
        if (api.toast) api.toast('Saved material recipe ' + (d.name || rec.name), 'ok');
        if (api.refreshTree) api.refreshTree();
        refreshCatalog(d.name || rec.name);
      });
    });

    q('#wbmfMatCookBtn').addEventListener('click', function () {
      var rec = collectRecipe();
      if (!rec.name) {
        api.toast('Enter a material name first.', 'err');
        return;
      }
      statusEl.textContent = 'Cooking .bimage + .decl' + (rec.bake_vt ? ' + .mega2 VT...' : '...');
      callWbSerial(api, 'material', 'cook_material', rec).then(function (resp) {
        if (!el.isConnected) return;
        if (!resp || !resp.ok || !resp.data) {
          var msg = (resp && (resp.error || (resp.data && resp.data.error))) || 'Material cook failed';
          statusEl.textContent = msg;
          api.toast(msg, 'err');
          return;
        }
        var d = resp.data;
        if (d.auto_alphatest_applied) {
          chkAlpha.checked = true;
          chkTwo.checked = true;
        }
        updateBadge();
        var notes = [d.decl_rel_path];
        if (d.auto_alphatest_applied) notes.push('auto-cutout alphatest');
        if (d.color2_enforced) notes.push('color2 clamped > 0');
        if (d.vt_baked) notes.push('VT ' + (d.vt_page_count || 0) + ' pages');
        statusEl.textContent = 'Cooked: ' + notes.join(' | ');
        if (api.toast) api.toast('Cooked ' + d.name + ' (' + d.shader_family + ')', 'ok');
        if (api.refreshTree) api.refreshTree();
        if (d.decl_rel_path && api.openFile) api.openFile(d.decl_rel_path);
        if (api.requestViewportRefresh) api.requestViewportRefresh();
        refreshCatalog(d.name);
      });
    });

    updateBadge();
    refreshCatalog('');
  }

  /* =========================================================================
   * Workbench 5: FX, Particle, Ribbon, Vector-Field (.fga) & Timeline ('fx')
   * ========================================================================= */

  function mountFxWorkbench(el, api) {
    if (!el) return;
    ensureStyles();

    if (!api || !api.getModDir || !api.getModDir()) {
      el.innerHTML =
        '<div class="wbmf-root">' +
          '<div class="wbmf-bar">' +
            '<strong>FX, Particle &amp; .fga Vector-Field Workbench</strong>' +
            '<span class="wbmf-muted">Open or initialize a mod project to author multi-stage FX and 3D .fga vector fields.</span>' +
          '</div>' +
        '</div>';
      return;
    }

    var stagesState = [
      { type: 'FX_PARTICLE', target: 'weapons/plasma_rifle/impact_default', delay: 0.0, duration: 1.5, color2: [2.0, 1.0, 0.4, 1.0] },
      { type: 'FX_RENDERPARM', target: 'color2', delay: 0.0, duration: 0.6, color2: [4.0, 1.8, 0.5, 1.0] },
      { type: 'FX_LIGHT', target: 'lights/gaus', delay: 0.0, duration: 0.5, color2: [1.0, 0.8, 0.5, 1.0] }
    ];

    var presetOpts = FGA_PRESETS.map(function (p) {
      return '<option value="' + escHtml(p.id) + '">' + escHtml(p.label) + '</option>';
    }).join('');

    el.innerHTML =
      '<div class="wbmf-root" data-wb="fx">' +
        '<div class="wbmf-bar">' +
          '<strong style="font-size:11px;">FX &amp; Particles</strong>' +
          '<select id="wbmfFxSelect" title="FX assets in project"><option value="">(New FX)</option></select>' +
          '<button type="button" class="btn st-btn small" id="wbmfFxNewBtn">New</button>' +
          '<button type="button" class="btn st-btn small" id="wbmfFxOpenBtn">Open .decl</button>' +
          '<span class="st-pill" id="wbmfFxBadge">3 stages</span>' +
        '</div>' +
        '<div class="wbmf-grid">' +
          '<div class="wbmf-field">' +
            '<label for="wbmfFxName">FX Name (effects/&lt;name&gt;.decl)</label>' +
            '<input type="text" id="wbmfFxName" value="argent_burst" placeholder="e.g. argent_burst" />' +
          '</div>' +
          '<div class="wbmf-field">' +
            '<label for="wbmfFxBoundFga">GPU Particle Vector-Field (.fga)</label>' +
            '<input type="text" id="wbmfFxBoundFga" placeholder=".studio/sources/vectorfields/vortex.fga" />' +
          '</div>' +
        '</div>' +
        '<div class="wbmf-checks">' +
          '<label><input type="checkbox" id="wbmfFxEmitPrt" checked /> Emit Companion particles/&lt;name&gt;.decl</label>' +
          '<label>HDR color2 Peak:' +
            '<input type="number" id="wbmfFxC2R" step="0.2" value="4.0" style="width:52px;height:21px;" title="R" />' +
            '<input type="number" id="wbmfFxC2G" step="0.2" value="1.8" style="width:52px;height:21px;" title="G" />' +
            '<input type="number" id="wbmfFxC2B" step="0.2" value="0.5" style="width:52px;height:21px;" title="B" />' +
          '</label>' +
        '</div>' +
        '<div class="wbmf-section">' +
          '<div class="wbmf-sec-head">' +
            '<span>Multi-Stage Event Timeline (Decl / delay s / duration s)</span>' +
            '<button type="button" class="btn st-btn small" id="wbmfFxAddStageBtn">+ Add Stage</button>' +
          '</div>' +
          '<div id="wbmfFxStagesHost" style="display:flex;flex-direction:column;gap:4px;"></div>' +
        '</div>' +
        '<div class="wbmf-section">' +
          '<div class="wbmf-sec-head">' +
            '<span>3D Fluid Grid Vector-Field Baker (.fga F-805 CSV)</span>' +
            '<button type="button" class="btn st-btn small" id="wbmfFgaBakeBtn">Bake .fga Field</button>' +
          '</div>' +
          '<div class="wbmf-grid-3">' +
            '<div class="wbmf-field">' +
              '<label for="wbmfFgaName">Field Name</label>' +
              '<input type="text" id="wbmfFgaName" value="argent_vortex" />' +
            '</div>' +
            '<div class="wbmf-field">' +
              '<label for="wbmfFgaPreset">Preset</label>' +
              '<select id="wbmfFgaPreset">' + presetOpts + '</select>' +
            '</div>' +
            '<div class="wbmf-field">' +
              '<label for="wbmfFgaRes">Grid Res &amp; Intensity</label>' +
              '<div style="display:flex;gap:4px;">' +
                '<input type="number" id="wbmfFgaRes" min="2" max="64" value="16" title="Cubic resolution N x N x N" />' +
                '<input type="number" id="wbmfFgaIntensity" step="10" value="140" title="Velocity intensity" />' +
              '</div>' +
            '</div>' +
          '</div>' +
        '</div>' +
        '<div class="wbmf-actions">' +
          '<span class="wbmf-muted" id="wbmfFxStatus" style="margin-right:auto;">Ready.</span>' +
          '<button type="button" class="btn st-btn small" id="wbmfFxSaveBtn">Save FX Recipe</button>' +
          '<button type="button" class="btn st-btn primary small" id="wbmfFxCookBtn">Cook FX &amp; Particles</button>' +
        '</div>' +
      '</div>';

    var q = function (sel) { return el.querySelector(sel); };
    var selFx = q('#wbmfFxSelect');
    var inName = q('#wbmfFxName');
    var inBoundFga = q('#wbmfFxBoundFga');
    var chkEmitPrt = q('#wbmfFxEmitPrt');
    var inC2R = q('#wbmfFxC2R');
    var inC2G = q('#wbmfFxC2G');
    var inC2B = q('#wbmfFxC2B');
    var stagesHost = q('#wbmfFxStagesHost');
    var badge = q('#wbmfFxBadge');
    var statusEl = q('#wbmfFxStatus');

    function renderStages() {
      badge.textContent = stagesState.length + (stagesState.length === 1 ? ' stage' : ' stages');
      var html = '';
      for (var i = 0; i < stagesState.length; ++i) {
        var st = stagesState[i];
        var tOpts = FX_STAGE_TYPES.map(function (t) {
          return '<option value="' + t + '"' + (st.type === t ? ' selected' : '') + '>' + t + '</option>';
        }).join('');
        html +=
          '<div class="wbmf-stage-row" data-idx="' + i + '">' +
            '<select class="wbmf-st-type">' + tOpts + '</select>' +
            '<input type="text" class="wbmf-st-target" value="' + escHtml(st.target || '') + '" placeholder="decl / parm / sound" />' +
            '<input type="number" class="wbmf-st-delay" step="0.05" value="' + Number(st.delay || 0) + '" title="Start delay (s)" />' +
            '<input type="number" class="wbmf-st-dur" step="0.1" value="' + Number(st.duration || 1) + '" title="Duration (s)" />' +
            '<button type="button" class="btn st-btn small wbmf-st-del" title="Remove stage">x</button>' +
          '</div>';
      }
      stagesHost.innerHTML = html;

      var rows = stagesHost.querySelectorAll('.wbmf-stage-row');
      for (var r = 0; r < rows.length; ++r) {
        (function (rowEl) {
          var idx = parseInt(rowEl.getAttribute('data-idx'), 10);
          rowEl.querySelector('.wbmf-st-type').addEventListener('change', function (ev) {
            stagesState[idx].type = ev.target.value;
            if (ev.target.value === 'FX_RENDERPARM' && !stagesState[idx].target) {
              stagesState[idx].target = 'color2';
              rowEl.querySelector('.wbmf-st-target').value = 'color2';
            }
          });
          rowEl.querySelector('.wbmf-st-target').addEventListener('input', function (ev) {
            stagesState[idx].target = ev.target.value;
          });
          rowEl.querySelector('.wbmf-st-delay').addEventListener('input', function (ev) {
            stagesState[idx].delay = parseFloat(ev.target.value) || 0;
          });
          rowEl.querySelector('.wbmf-st-dur').addEventListener('input', function (ev) {
            stagesState[idx].duration = parseFloat(ev.target.value) || 0.5;
          });
          rowEl.querySelector('.wbmf-st-del').addEventListener('click', function () {
            if (stagesState.length <= 1) return;
            stagesState.splice(idx, 1);
            renderStages();
          });
        })(rows[r]);
      }
    }

    function buildFxRecipe() {
      var nm = (inName.value || '').trim();
      var fgaPath = (inBoundFga.value || '').trim();
      var c2Peak = [numVal(inC2R, 4.0), numVal(inC2G, 1.8), numVal(inC2B, 0.5), 1.0];
      var builtStages = stagesState.map(function (s, idx) {
        var o = {
          name: s.type.toLowerCase() + '_' + idx,
          type: s.type,
          delay: Number(s.delay || 0),
          duration: Math.max(Number(s.duration || 0.5), 0.05)
        };
        var tgt = (s.target || '').trim();
        if (s.type === 'FX_PARTICLE') {
          if (tgt) o.particle = tgt;
        } else if (s.type === 'FX_RENDERPARM') {
          o.parm = tgt || 'color2';
          o.keyframes = [
            { time: Number(s.delay || 0), duration: Math.max(Number(s.duration || 0.4) * 0.5, 0.05), color2: c2Peak },
            { time: Number(s.delay || 0) + Math.max(Number(s.duration || 0.4) * 0.5, 0.05),
              duration: Math.max(Number(s.duration || 0.4) * 0.5, 0.05),
              color2: [c2Peak[0] * 0.35, c2Peak[1] * 0.35, c2Peak[2] * 0.35, 1.0] }
          ];
        } else if (s.type === 'FX_LIGHT') {
          o.light_material = tgt || 'lights/gaus';
          o.intensity = 4.5;
        } else if (s.type === 'FX_SOUND') {
          o.sound = tgt || 'play_explosion_medium';
        } else if (s.type === 'FX_MODEL') {
          o.model = tgt || 'models/fx/shockwave_ring.lwo';
        } else if (s.type === 'FX_RIBBON') {
          o.ribbon = tgt || 'ribbons/plasma_trail';
        } else if (s.type === 'FX_DECAL') {
          o.material = tgt || 'textures/decals/scorch/scorch_01';
        } else if (s.type === 'FX_FLARE') {
          o.flare = tgt || 'flares/argent_glow';
        } else if (s.type === 'FX_HURT_TRIGGER') {
          o.damage_decl = tgt || 'damage/hazard/fire';
        }
        return o;
      });

      var rec = {
        name: nm,
        emit_particle_decl: !!chkEmitPrt.checked,
        vectorfield_fga: fgaPath,
        stages: builtStages
      };
      if (chkEmitPrt.checked) {
        rec.particle_system = {
          particle_name: nm,
          count: 48,
          lifetime: 1.25,
          speed: 72.0,
          vectorfield_fga: fgaPath
        };
      }
      return rec;
    }

    function refreshCatalog(selectName) {
      return callWbSerial(api, 'fx', 'list_fx', {}).then(function (resp) {
        if (!el.isConnected) return;
        if (!resp || !resp.ok || !resp.data) return;
        var list = resp.data.fx || [];
        var cur = selectName || selFx.value;
        var html = '<option value="">(New FX)</option>';
        for (var i = 0; i < list.length; ++i) {
          var f = list[i];
          var lbl = f.name + ' (' + (f.stage_count || 0) + ' ev' + (f.has_color2_driver ? ', color2' : '') + ')';
          html += '<option value="' + escHtml(f.name) + '"' + (f.name === cur ? ' selected' : '') + '>' + escHtml(lbl) + '</option>';
        }
        selFx.innerHTML = html;
      });
    }

    selFx.addEventListener('change', function () {
      var nm = selFx.value;
      if (!nm) return;
      callWbSerial(api, 'fx', 'inspect_fx', { name: nm }).then(function (resp) {
        if (!el.isConnected) return;
        if (!resp || !resp.ok || !resp.data) return;
        var d = resp.data;
        inName.value = d.name || nm;
        var r = (d.recipe && typeof d.recipe === 'object') ? d.recipe : null;
        if (r && Array.isArray(r.stages) && r.stages.length > 0) {
          chkEmitPrt.checked = !!r.emit_particle_decl;
          inBoundFga.value = r.vectorfield_fga || '';
          stagesState = r.stages.map(function (s) {
            var tgt = s.particle || s.parm || s.light_material || s.sound || s.model ||
                      s.ribbon || s.material || s.flare || s.damage_decl || '';
            if (Array.isArray(s.keyframes) && s.keyframes.length > 0 && Array.isArray(s.keyframes[0].color2)) {
              var kc = s.keyframes[0].color2;
              inC2R.value = kc[0] != null ? kc[0] : 4.0;
              inC2G.value = kc[1] != null ? kc[1] : 1.8;
              inC2B.value = kc[2] != null ? kc[2] : 0.5;
            }
            return {
              type: s.type || 'FX_PARTICLE',
              target: tgt,
              delay: Number(s.delay || 0),
              duration: Number(s.duration || 1.0)
            };
          });
        } else if (Array.isArray(d.stage_types) && d.stage_types.length > 0) {
          stagesState = d.stage_types.map(function (st) {
            return { type: st, target: st === 'FX_RENDERPARM' ? 'color2' : '', delay: 0, duration: 1.0 };
          });
        }
        renderStages();
        statusEl.textContent = 'Loaded ' + (d.decl_rel_path || nm);
      });
    });

    q('#wbmfFxAddStageBtn').addEventListener('click', function () {
      stagesState.push({ type: 'FX_PARTICLE', target: '', delay: 0.0, duration: 1.0 });
      renderStages();
    });

    q('#wbmfFxNewBtn').addEventListener('click', function () {
      selFx.value = '';
      inName.value = 'new_effect';
      stagesState = [
        { type: 'FX_PARTICLE', target: '', delay: 0.0, duration: 1.2 },
        { type: 'FX_RENDERPARM', target: 'color2', delay: 0.0, duration: 0.5 }
      ];
      renderStages();
      inName.focus();
    });

    q('#wbmfFxOpenBtn').addEventListener('click', function () {
      var nm = (selFx.value || inName.value || '').trim();
      if (!nm) return;
      api.openFile('effects/' + nm + '.decl');
    });

    q('#wbmfFgaBakeBtn').addEventListener('click', function () {
      var fname = (q('#wbmfFgaName').value || '').trim();
      if (!fname) {
        api.toast('Enter a .fga vector-field name.', 'err');
        return;
      }
      var resN = Math.max(2, Math.min(64, Math.round(numVal(q('#wbmfFgaRes'), 16))));
      var inten = numVal(q('#wbmfFgaIntensity'), 140);
      var preset = q('#wbmfFgaPreset').value;
      statusEl.textContent = 'Baking 3D .fga vector field (' + resN + '^3)...';
      callWbSerial(api, 'fx', 'cook_vectorfield_fga', {
        name: fname,
        preset: preset,
        resolution: [resN, resN, resN],
        bounds_min: [-128, -128, -128],
        bounds_max: [128, 128, 128],
        intensity: inten
      }).then(function (resp) {
        if (!el.isConnected) return;
        if (!resp || !resp.ok || !resp.data) {
          var msg = (resp && (resp.error || (resp.data && resp.data.error))) || '.fga bake failed';
          statusEl.textContent = msg;
          api.toast(msg, 'err');
          return;
        }
        var d = resp.data;
        inBoundFga.value = d.rel_path || '';
        statusEl.textContent = 'Baked ' + d.rel_path + ' (' + d.vector_count + ' vectors, avg |v|=' + Number(d.avg_magnitude || 0).toFixed(1) + ')';
        if (api.toast) api.toast('Baked 3D vector field ' + d.name + '.fga', 'ok');
        if (api.refreshTree) api.refreshTree();
      });
    });

    q('#wbmfFxSaveBtn').addEventListener('click', function () {
      var rec = buildFxRecipe();
      if (!rec.name) {
        api.toast('Enter an FX name first.', 'err');
        return;
      }
      statusEl.textContent = 'Saving FX recipe...';
      callWbSerial(api, 'fx', 'save_fx_recipe', rec).then(function (resp) {
        if (!el.isConnected) return;
        if (!resp || !resp.ok) {
          var msg = (resp && (resp.error || (resp.data && resp.data.error))) || 'Save failed';
          statusEl.textContent = msg;
          api.toast(msg, 'err');
          return;
        }
        var d = resp.data || {};
        statusEl.textContent = 'Saved ' + (d.recipe_rel_path || rec.name);
        if (api.toast) api.toast('Saved FX recipe ' + (d.name || rec.name), 'ok');
        if (api.refreshTree) api.refreshTree();
        refreshCatalog(d.name || rec.name);
      });
    });

    q('#wbmfFxCookBtn').addEventListener('click', function () {
      var rec = buildFxRecipe();
      if (!rec.name) {
        api.toast('Enter an FX name first.', 'err');
        return;
      }
      statusEl.textContent = 'Cooking effects/' + rec.name + '.decl...';
      callWbSerial(api, 'fx', 'cook_fx', rec).then(function (resp) {
        if (!el.isConnected) return;
        if (!resp || !resp.ok || !resp.data) {
          var msg = (resp && (resp.error || (resp.data && resp.data.error))) || 'FX cook failed';
          statusEl.textContent = msg;
          api.toast(msg, 'err');
          return;
        }
        var d = resp.data;
        statusEl.textContent = 'Cooked ' + d.decl_rel_path + ' (' + d.event_count + ' events' +
          (d.has_particle_decl ? ' + ' + d.particle_rel_path : '') + ')';
        if (api.toast) api.toast('Cooked FX ' + d.name, 'ok');
        if (api.refreshTree) api.refreshTree();
        if (d.decl_rel_path && api.openFile) api.openFile(d.decl_rel_path);
        if (api.requestViewportRefresh) api.requestViewportRefresh();
        refreshCatalog(d.name);
      });
    });

    renderStages();
    refreshCatalog('');
  }

  window.DfWorkbenches.material = { mount: mountMaterialWorkbench };
  window.DfWorkbenches.fx = { mount: mountFxWorkbench };
})();
