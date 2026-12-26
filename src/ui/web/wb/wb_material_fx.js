/* wb_material_fx.js -- Materials & Shader Workbench and FX & Particles Workbench UI.
 * Pure 7-bit ASCII. Styled strictly with studio.css tokens and flat hairline .st-section rows.
 */
(function () {
  'use strict';

  window.DfWorkbenches = window.DfWorkbenches || {};

  var SHADER_FAMILIES = [
    { id: 'layered',       label: 'Layered PBR Surface' },
    { id: 'basicemissive', label: 'Emissive Surface' },
    { id: 'skinvmtr',      label: 'Skinned Character / Weapon' },
    { id: 'outside',       label: 'World / Virtual Texture' },
    { id: 'particle',      label: 'Particle Sprite' },
    { id: 'hair',          label: 'Alpha-Tested Hair / Foliage' },
    { id: 'ribbon',        label: 'Beam / Trail Ribbon' },
    { id: 'modelframes',   label: 'Animated Mesh Frames' },
    { id: 'softsurface',   label: 'Soft Translucent Surface' },
    { id: 'refraction',    label: 'Glass / Heat Refraction' }
  ];

  var FX_STAGE_TYPES = [
    { id: 'FX_PARTICLE',     label: 'Particle Burst' },
    { id: 'FX_RENDERPARM',   label: 'Glow / Color Curve' },
    { id: 'FX_LIGHT',        label: 'Dynamic Light' },
    { id: 'FX_SOUND',        label: 'Sound Event' },
    { id: 'FX_MODEL',        label: 'Shockwave Mesh' },
    { id: 'FX_RIBBON',       label: 'Trail Ribbon' },
    { id: 'FX_DECAL',        label: 'Impact Decal' },
    { id: 'FX_FLARE',        label: 'Lens Flare' },
    { id: 'FX_HURT_TRIGGER', label: 'Damage Volume' }
  ];

  var FGA_PRESETS = [
    { id: 'vortex',           label: 'Vortex Cyclone' },
    { id: 'curl_turbulence',  label: 'Curl Turbulence' },
    { id: 'radial_burst',     label: 'Radial Shockwave' },
    { id: 'updraft_column',   label: 'Thermal Updraft' },
    { id: 'directional_wind', label: 'Directional Wind' }
  ];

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
      '.wbmf-root { display:flex; flex-direction:column; min-width:0; color:var(--text); }',
      '.wbmf-bar { display:flex; align-items:center; gap:6px; flex-wrap:wrap; }',
      '.wbmf-bar select { min-width:150px; flex:1 1 150px; height:26px; }',
      '.wbmf-grid { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:8px 10px; }',
      '.wbmf-grid-3 { display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:8px; }',
      '.wbmf-grid-4 { display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:6px; }',
      '.wbmf-field { display:flex; flex-direction:column; gap:3px; min-width:0; }',
      '.wbmf-field label { font-size:11px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }',
      '.wbmf-field input[type=text], .wbmf-field input[type=number], .wbmf-field select { width:100%; height:26px; }',
      '.wbmf-stage-row { display:grid; grid-template-columns:130px minmax(80px,1fr) 58px 58px auto; gap:5px; align-items:center; padding:3px 0; }',
      '.wbmf-stage-row select, .wbmf-stage-row input { height:25px; min-width:0; }',
      '.wbmf-actions { display:flex; align-items:center; justify-content:flex-end; gap:8px; flex-wrap:wrap; padding-top:6px; }'
    ].join('\n');
    document.head.appendChild(st);
  }

  function numVal(el, fallback) {
    if (!el) return fallback;
    var n = parseFloat(el.value);
    return isFinite(n) ? n : fallback;
  }

  function toggleRowHtml(id, label, checked) {
    return '<div class="df-wb-toggle-row">' +
      '<span>' + escHtml(label) + '</span>' +
      '<label class="ti-toggle">' +
        '<input type="checkbox" class="ti-toggle-input" id="' + id + '"' + (checked ? ' checked' : '') + '>' +
        '<span class="ti-toggle-track"></span>' +
      '</label>' +
    '</div>';
  }

  /* =========================================================================
   * Material & Shader Workbench ('material')
   * ========================================================================= */
  function mountMaterialWorkbench(el, api) {
    if (!el) return;
    ensureStyles();

    if (!api || !api.getModDir || !api.getModDir()) {
      el.innerHTML = '<div class="list-empty">Open or create a mod workspace to author materials and textures.</div>';
      return;
    }

    var famOpts = SHADER_FAMILIES.map(function (f) {
      return '<option value="' + escHtml(f.id) + '">' + escHtml(f.label) + '</option>';
    }).join('');

    el.innerHTML =
      '<div class="wbmf-root" data-wb="material">' +
        '<div class="st-section">' +
          '<div class="wbmf-bar">' +
            '<select id="wbmfMatSelect" aria-label="Materials in mod"><option value="">New Material</option></select>' +
            '<button type="button" class="btn st-btn" id="wbmfMatNewBtn">New</button>' +
            '<button type="button" class="btn st-btn" id="wbmfMatOpenBtn">Open Declaration</button>' +
          '</div>' +
          '<div class="wbmf-grid">' +
            '<div class="wbmf-field">' +
              '<label for="wbmfMatName">Material Name</label>' +
              '<input type="text" id="wbmfMatName" placeholder="marauder_axe" value="custom_surface">' +
            '</div>' +
            '<div class="wbmf-field">' +
              '<label for="wbmfMatFamily">Surface Type</label>' +
              '<select id="wbmfMatFamily">' + famOpts + '</select>' +
            '</div>' +
          '</div>' +
        '</div>' +

        '<div class="st-section">' +
          '<div class="st-section-head"><h3 class="st-section-title">Texture Maps</h3></div>' +
          '<div class="wbmf-grid">' +
            '<div class="wbmf-field">' +
              '<label for="wbmfMatAlbedo">Base Color / Cutout (.png, .tga)</label>' +
              '<input type="text" id="wbmfMatAlbedo" placeholder=".studio/sources/textures/albedo.png">' +
            '</div>' +
            '<div class="wbmf-field">' +
              '<label for="wbmfMatNormal">Normal Map (.png, .tga)</label>' +
              '<input type="text" id="wbmfMatNormal" placeholder=".studio/sources/textures/normal.png">' +
            '</div>' +
            '<div class="wbmf-field">' +
              '<label for="wbmfMatMR">Metallic &amp; Roughness (.png, .tga)</label>' +
              '<input type="text" id="wbmfMatMR" placeholder=".studio/sources/textures/orm.png">' +
            '</div>' +
            '<div class="wbmf-field">' +
              '<label for="wbmfMatMask">Alpha Mask / Light Cookie</label>' +
              '<input type="text" id="wbmfMatMask" placeholder=".studio/sources/textures/mask.png">' +
            '</div>' +
          '</div>' +
          '<div class="wbmf-field">' +
            '<label>Emissive Tint &amp; Intensity (R, G, B, A)</label>' +
            '<div class="wbmf-grid-4">' +
              '<input type="number" id="wbmfMatC2R" step="0.1" value="1.5" aria-label="Red">' +
              '<input type="number" id="wbmfMatC2G" step="0.1" value="1.2" aria-label="Green">' +
              '<input type="number" id="wbmfMatC2B" step="0.1" value="1.0" aria-label="Blue">' +
              '<input type="number" id="wbmfMatC2A" step="0.1" value="1.0" aria-label="Alpha">' +
            '</div>' +
          '</div>' +
        '</div>' +

        '<div class="st-section">' +
          '<div class="st-section-head"><h3 class="st-section-title">Surface Options</h3></div>' +
          toggleRowHtml('wbmfMatFlipY', 'Flip DirectX Normal Green Channel', false) +
          toggleRowHtml('wbmfMatAlpha', 'Alpha Cutout Masking', false) +
          toggleRowHtml('wbmfMatTwoSided', 'Render Two-Sided', false) +
          toggleRowHtml('wbmfMatVT', 'Bake Streamed Virtual Texture', false) +
          '<details class="st-disclosure">' +
            '<summary>Animated video &amp; vector-field bindings</summary>' +
            '<div class="st-disclosure-body wbmf-grid" style="padding-top:8px;">' +
              '<div class="wbmf-field">' +
                '<label for="wbmfMatVideo">Video Texture (.bk2)</label>' +
                '<div style="display:flex;gap:4px;">' +
                  '<input type="text" id="wbmfMatVideo" placeholder="video/uac/feed.bk2">' +
                  '<select id="wbmfMatVideoMode" style="width:82px;flex:none;">' +
                    '<option value="loop">Loop</option>' +
                    '<option value="clamp">Play Once</option>' +
                  '</select>' +
                '</div>' +
              '</div>' +
              '<div class="wbmf-field">' +
                '<label for="wbmfMatFga">Light Projection / Vector Field</label>' +
                '<input type="text" id="wbmfMatFga" placeholder="lights/gaus">' +
              '</div>' +
            '</div>' +
          '</details>' +
        '</div>' +

        '<div class="st-section">' +
          '<div class="wbmf-actions">' +
            '<span class="st-note" id="wbmfMatStatus" style="margin-right:auto;">Hand-authored comments preserved on cook.</span>' +
            '<button type="button" class="btn st-btn" id="wbmfMatSaveBtn">Save Recipe</button>' +
            '<button type="button" class="btn st-btn primary" id="wbmfMatCookBtn">Cook Material</button>' +
          '</div>' +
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
    var statusEl = q('#wbmfMatStatus');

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
        if (fgaOrLight.toLowerCase().indexOf('.fga') >= 0) rec.vectorfield_fga = fgaOrLight;
        else rec.lightatlas = fgaOrLight;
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
    }

    function refreshCatalog(selectName) {
      return callWbSerial(api, 'material', 'list_materials', {}).then(function (resp) {
        if (!el.isConnected || !resp || !resp.ok || !resp.data) return;
        var list = resp.data.materials || [];
        var cur = selectName || selMat.value;
        var html = '<option value="">New Material</option>';
        for (var i = 0; i < list.length; ++i) {
          var m = list[i];
          html += '<option value="' + escHtml(m.name) + '"' + (m.name === cur ? ' selected' : '') + '>' + escHtml(m.name) + '</option>';
        }
        selMat.innerHTML = html;
      });
    }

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
      inName.focus();
    });

    q('#wbmfMatOpenBtn').addEventListener('click', function () {
      var nm = (selMat.value || inName.value || '').trim();
      if (!nm) return;
      api.openFile('materials/' + nm + '.decl');
    });

    q('#wbmfMatSaveBtn').addEventListener('click', function () {
      var rec = collectRecipe();
      if (!rec.name) { api.toast('Enter a material name first.', 'err'); return; }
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
        refreshCatalog(d.name || rec.name);
      });
    });

    q('#wbmfMatCookBtn').addEventListener('click', function () {
      var rec = collectRecipe();
      if (!rec.name) { api.toast('Enter a material name first.', 'err'); return; }
      statusEl.textContent = 'Cooking material...';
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
        statusEl.textContent = 'Cooked ' + (d.decl_rel_path || d.name);
        if (api.toast) api.toast('Cooked material ' + d.name, 'ok');
        if (api.requestViewportRefresh) api.requestViewportRefresh();
        refreshCatalog(d.name);
      });
    });

    refreshCatalog('');
  }

  /* =========================================================================
   * FX & Particles Workbench ('fx')
   * ========================================================================= */
  function mountFxWorkbench(el, api) {
    if (!el) return;
    ensureStyles();

    if (!api || !api.getModDir || !api.getModDir()) {
      el.innerHTML = '<div class="list-empty">Open or create a mod workspace to author visual effects and particles.</div>';
      return;
    }

    var stagesState = [
      { type: 'FX_PARTICLE',   target: 'weapons/plasma_rifle/impact_default', delay: 0.0, duration: 1.5 },
      { type: 'FX_RENDERPARM', target: 'color2',                              delay: 0.0, duration: 0.6 },
      { type: 'FX_LIGHT',      target: 'lights/gaus',                         delay: 0.0, duration: 0.5 }
    ];

    var presetOpts = FGA_PRESETS.map(function (p) {
      return '<option value="' + escHtml(p.id) + '">' + escHtml(p.label) + '</option>';
    }).join('');

    el.innerHTML =
      '<div class="wbmf-root" data-wb="fx">' +
        '<div class="st-section">' +
          '<div class="wbmf-bar">' +
            '<select id="wbmfFxSelect" aria-label="Visual effects in mod"><option value="">New Effect</option></select>' +
            '<button type="button" class="btn st-btn" id="wbmfFxNewBtn">New</button>' +
            '<button type="button" class="btn st-btn" id="wbmfFxOpenBtn">Open Declaration</button>' +
          '</div>' +
          '<div class="wbmf-grid">' +
            '<div class="wbmf-field">' +
              '<label for="wbmfFxName">Effect Name</label>' +
              '<input type="text" id="wbmfFxName" value="argent_burst" placeholder="argent_burst">' +
            '</div>' +
            '<div class="wbmf-field">' +
              '<label>Glow Peak Color (R, G, B)</label>' +
              '<div class="wbmf-grid-3">' +
                '<input type="number" id="wbmfFxC2R" step="0.2" value="4.0" aria-label="Peak Red">' +
                '<input type="number" id="wbmfFxC2G" step="0.2" value="1.8" aria-label="Peak Green">' +
                '<input type="number" id="wbmfFxC2B" step="0.2" value="0.5" aria-label="Peak Blue">' +
              '</div>' +
            '</div>' +
          '</div>' +
          toggleRowHtml('wbmfFxEmitPrt', 'Generate Companion Particle Declaration', true) +
        '</div>' +

        '<div class="st-section">' +
          '<div class="st-section-head">' +
            '<h3 class="st-section-title">Effect Stages</h3>' +
            '<button type="button" class="btn st-btn small" id="wbmfFxAddStageBtn">Add Stage</button>' +
          '</div>' +
          '<div id="wbmfFxStagesHost"></div>' +
        '</div>' +

        '<div class="st-section">' +
          '<div class="st-section-head">' +
            '<h3 class="st-section-title">3D Particle Vector Field</h3>' +
            '<button type="button" class="btn st-btn small" id="wbmfFgaBakeBtn">Bake Vector Field</button>' +
          '</div>' +
          '<div class="wbmf-grid-3">' +
            '<div class="wbmf-field">' +
              '<label for="wbmfFgaName">Field Name</label>' +
              '<input type="text" id="wbmfFgaName" value="argent_vortex">' +
            '</div>' +
            '<div class="wbmf-field">' +
              '<label for="wbmfFgaPreset">Motion Preset</label>' +
              '<select id="wbmfFgaPreset">' + presetOpts + '</select>' +
            '</div>' +
            '<div class="wbmf-field">' +
              '<label for="wbmfFgaRes">Resolution &amp; Force</label>' +
              '<div style="display:flex;gap:4px;">' +
                '<input type="number" id="wbmfFgaRes" min="2" max="64" value="16" title="Grid resolution">' +
                '<input type="number" id="wbmfFgaIntensity" step="10" value="140" title="Velocity force">' +
              '</div>' +
            '</div>' +
          '</div>' +
          '<div class="wbmf-field">' +
            '<label for="wbmfFxBoundFga">Active Vector Field Path</label>' +
            '<input type="text" id="wbmfFxBoundFga" placeholder=".studio/sources/vectorfields/argent_vortex.fga">' +
          '</div>' +
        '</div>' +

        '<div class="st-section">' +
          '<div class="wbmf-actions">' +
            '<span class="st-note" id="wbmfFxStatus" style="margin-right:auto;">Ready.</span>' +
            '<button type="button" class="btn st-btn" id="wbmfFxSaveBtn">Save Recipe</button>' +
            '<button type="button" class="btn st-btn primary" id="wbmfFxCookBtn">Cook Effect</button>' +
          '</div>' +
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
    var statusEl = q('#wbmfFxStatus');

    function renderStages() {
      var html = '';
      for (var i = 0; i < stagesState.length; ++i) {
        var st = stagesState[i];
        var tOpts = FX_STAGE_TYPES.map(function (t) {
          return '<option value="' + t.id + '"' + (st.type === t.id ? ' selected' : '') + '>' + escHtml(t.label) + '</option>';
        }).join('');
        html +=
          '<div class="wbmf-stage-row" data-idx="' + i + '">' +
            '<select class="wbmf-st-type">' + tOpts + '</select>' +
            '<input type="text" class="wbmf-st-target" value="' + escHtml(st.target || '') + '" placeholder="Target asset or parameter">' +
            '<input type="number" class="wbmf-st-delay" step="0.05" value="' + Number(st.delay || 0) + '" title="Start delay (seconds)">' +
            '<input type="number" class="wbmf-st-dur" step="0.1" value="' + Number(st.duration || 1) + '" title="Duration (seconds)">' +
            '<button type="button" class="btn st-btn small danger wbmf-st-del" title="Remove stage">Remove</button>' +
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
        if (!el.isConnected || !resp || !resp.ok || !resp.data) return;
        var list = resp.data.fx || [];
        var cur = selectName || selFx.value;
        var html = '<option value="">New Effect</option>';
        for (var i = 0; i < list.length; ++i) {
          var f = list[i];
          html += '<option value="' + escHtml(f.name) + '"' + (f.name === cur ? ' selected' : '') + '>' + escHtml(f.name) + '</option>';
        }
        selFx.innerHTML = html;
      });
    }

    selFx.addEventListener('change', function () {
      var nm = selFx.value;
      if (!nm) return;
      callWbSerial(api, 'fx', 'inspect_fx', { name: nm }).then(function (resp) {
        if (!el.isConnected || !resp || !resp.ok || !resp.data) return;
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
      if (!fname) { api.toast('Enter a vector field name.', 'err'); return; }
      var resN = Math.max(2, Math.min(64, Math.round(numVal(q('#wbmfFgaRes'), 16))));
      var inten = numVal(q('#wbmfFgaIntensity'), 140);
      var preset = q('#wbmfFgaPreset').value;
      statusEl.textContent = 'Baking 3D vector field...';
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
          var msg = (resp && (resp.error || (resp.data && resp.data.error))) || 'Vector field bake failed';
          statusEl.textContent = msg;
          api.toast(msg, 'err');
          return;
        }
        var d = resp.data;
        inBoundFga.value = d.rel_path || '';
        statusEl.textContent = 'Baked ' + d.rel_path;
        if (api.toast) api.toast('Baked vector field ' + d.name, 'ok');
      });
    });

    q('#wbmfFxSaveBtn').addEventListener('click', function () {
      var rec = buildFxRecipe();
      if (!rec.name) { api.toast('Enter an effect name first.', 'err'); return; }
      statusEl.textContent = 'Saving recipe...';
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
        if (api.toast) api.toast('Saved effect recipe ' + (d.name || rec.name), 'ok');
        refreshCatalog(d.name || rec.name);
      });
    });

    q('#wbmfFxCookBtn').addEventListener('click', function () {
      var rec = buildFxRecipe();
      if (!rec.name) { api.toast('Enter an effect name first.', 'err'); return; }
      statusEl.textContent = 'Cooking effect...';
      callWbSerial(api, 'fx', 'cook_fx', rec).then(function (resp) {
        if (!el.isConnected) return;
        if (!resp || !resp.ok || !resp.data) {
          var msg = (resp && (resp.error || (resp.data && resp.data.error))) || 'Effect cook failed';
          statusEl.textContent = msg;
          api.toast(msg, 'err');
          return;
        }
        var d = resp.data;
        statusEl.textContent = 'Cooked ' + d.decl_rel_path;
        if (api.toast) api.toast('Cooked effect ' + d.name, 'ok');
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
