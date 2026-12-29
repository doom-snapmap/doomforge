/* wb_material_fx.js -- Materials & Shader Workbench and Phase 7 Multi-Stage Emitter
 * & 3D .fga Vector-Field FX Composer.
 * Pure 7-bit ASCII. Styled strictly with studio.css tokens (zero hardcoded hex colors).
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
    { id: 'FX_PARTICLE',     label: 'Particle',          icon: 'flame',       tone: 'ab-rust',   defTarget: 'weapons/plasma_rifle/impact_default' },
    { id: 'FX_RIBBON',       label: 'Ribbon',            icon: 'spline',      tone: 'ab-violet', defTarget: 'ribbons/plasma_trail' },
    { id: 'FX_LIGHT',        label: 'Light',             icon: 'sun',         tone: 'ab-gold',   defTarget: 'lights/gaus' },
    { id: 'FX_DECAL',        label: 'Decal',             icon: 'grid',        tone: 'ab-green',  defTarget: 'textures/decals/scorch/scorch_01' },
    { id: 'FX_SOUND',        label: 'Sound',             icon: 'volume-2',    tone: 'ab-teal',   defTarget: 'play_explosion_medium' },
    { id: 'FX_VECTORFIELD',  label: '.fga Vector Field', icon: 'wind',        tone: 'ab-blue',   defTarget: 'vortex' },
    { id: 'FX_RENDERPARM',   label: 'Glow Curve',        icon: 'sparkles',    tone: 'ab-violet', defTarget: 'color2' },
    { id: 'FX_MODEL',        label: 'Shockwave Mesh',    icon: 'box',         tone: 'ab-blue',   defTarget: 'models/fx/shockwave_ring.lwo' },
    { id: 'FX_FLARE',        label: 'Lens Flare',        icon: 'aperture',    tone: 'ab-gold',   defTarget: 'flares/argent_glow' },
    { id: 'FX_HURT_TRIGGER', label: 'Damage Volume',     icon: 'heart-crack', tone: 'ab-rust',   defTarget: 'damage/hazard/fire' }
  ];

  var FGA_PRESETS = [
    { id: 'vortex',           label: 'Vortex' },
    { id: 'updraft_column',   label: 'Updraft' },
    { id: 'radial_burst',     label: 'Radial Blast' },
    { id: 'curl_turbulence',  label: 'Curl' },
    { id: 'directional_wind', label: 'Directional Wind' }
  ];

  var rpcChain = Promise.resolve();
  function callWbSerial(api, wbId, action, params) {
    if (!api || !api.callWorkbench || !api.getModDir || !api.getModDir()) {
      return Promise.resolve(null);
    }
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

  function iconUse(name, toneCls) {
    return '<svg class="ui-icon' + (toneCls ? ' ' + toneCls : '') + '" aria-hidden="true"><use href="#icon-' + name + '"></use></svg>';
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

  function ensureStyles() {
    if (document.getElementById('df-wbmf-styles')) return;
    var st = document.createElement('style');
    st.id = 'df-wbmf-styles';
    st.textContent = [
      '.wbmf-grid { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:8px 10px; }',
      '.wbmf-grid-4 { display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:6px; }',
      '.wbmf-field { display:flex; flex-direction:column; gap:3px; min-width:0; }',
      '.wbmf-field label { font-size:11px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }',
      '.wbmf-field input[type=text], .wbmf-field input[type=number], .wbmf-field select { width:100%; height:25px; }',
      '.wbmf-fga-stage { height:158px; }',
      '.wbmf-add-pop { left:0; top:25px; min-width:206px; z-index:1950; }'
    ].join('\n');
    document.head.appendChild(st);
  }

  function evalVectorFieldAt(preset, nx, ny, nz, force, swirl) {
    var vx = 0, vy = 0, vz = 0;
    var r2 = Math.sqrt(nx * nx + ny * ny) + 0.001;
    if (preset === 'updraft_column') {
      var core = Math.exp(-r2 * 1.4);
      vx = (-ny * 0.35 * swirl - nx * 0.25) * force;
      vy = (nx * 0.35 * swirl - ny * 0.25) * force;
      vz = (0.45 + 0.95 * core) * force;
    } else if (preset === 'radial_burst') {
      var d3 = Math.sqrt(nx * nx + ny * ny + nz * nz) + 0.08;
      var mag = force / (0.6 + d3);
      vx = (nx / d3) * mag;
      vy = (ny / d3) * mag;
      vz = ((nz + 0.25) / d3) * mag;
    } else if (preset === 'curl_turbulence') {
      vx = Math.sin(ny * 3.1 + nz * 2.2) * force * swirl;
      vy = Math.cos(nx * 3.1 - nz * 1.9) * force * swirl;
      vz = Math.sin((nx + ny) * 2.6) * force * 0.75;
    } else if (preset === 'directional_wind') {
      vx = force;
      vy = Math.sin(nx * 2.4) * force * 0.28 * swirl;
      vz = 0.22 * force;
    } else {
      /* vortex */
      vx = (-ny / r2 * swirl - nx * 0.28) * force;
      vy = (nx / r2 * swirl - ny * 0.28) * force;
      vz = (0.35 + (1 - Math.min(1, r2)) * 0.55) * force;
    }
    return [vx, vy, vz];
  }

  /* =========================================================================
   * Material & Shader Workbench ('material')
   * ========================================================================= */
  function mountMaterialWorkbench(el, api) {
    if (!el) return;
    ensureStyles();

    var iv = (api && api.initialView) ? String(api.initialView) : '';
    var matSub = 'single';
    if (iv === 'mixer' || iv === 'material_mixer' || iv === 'paint' || iv === 'material-paint') matSub = 'mixer';
    else if (iv === 'atmosphere' || iv === 'reverb') matSub = 'atmosphere';

    function renderMatShell() {
      var modeBarHtml =
        '<div class="p7-modebar" role="tablist">' +
          '<button type="button" class="p7-modetab' + (matSub === 'single' ? ' active' : '') + '" data-msub="single">' + iconUse('swatch-book') + '<span>Single Surface</span></button>' +
          '<button type="button" class="p7-modetab' + (matSub === 'mixer' ? ' active' : '') + '" data-msub="mixer">' + iconUse('layers') + '<span>4-Layer &amp; Mask Paint</span></button>' +
          '<button type="button" class="p7-modetab' + (matSub === 'atmosphere' ? ' active' : '') + '" data-msub="atmosphere">' + iconUse('cloud-fog') + '<span>Atmosphere &amp; Reverb</span></button>' +
        '</div>';

      if (matSub !== 'single') {
        el.innerHTML = '<div class="p7-studio wbmf-root" data-wb="material">' + modeBarHtml + '<div id="wbmfP8Host"></div></div>';
        Array.prototype.forEach.call(el.querySelectorAll('[data-msub]'), function (btn) {
          btn.addEventListener('click', function () {
            matSub = btn.getAttribute('data-msub') || 'single';
            renderMatShell();
          });
        });
        var p8 = window.DoomforgeFrontierStudios;
        var host = el.querySelector('#wbmfP8Host');
        if (host && p8) {
          if (matSub === 'mixer') p8.mountStudio7Mixer(host, api);
          else p8.mountStudio5Atmosphere(host, api);
        }
        return;
      }

      mountSingleSurfaceBody(modeBarHtml);
    }

    function mountSingleSurfaceBody(modeBarHtml) {
    var openMatRel = (api && typeof api.getOpenFile === 'function') ? String(api.getOpenFile() || '') : '';
    var openMatStem = /^materials\//i.test(openMatRel) ? openMatRel.slice(openMatRel.lastIndexOf('/') + 1).replace(/\.decl$/i, '') : '';
    var famOpts = SHADER_FAMILIES.map(function (f) {
      return '<option value="' + escHtml(f.id) + '">' + escHtml(f.label) + '</option>';
    }).join('');

    el.innerHTML =
      '<div class="p7-studio wbmf-root" data-wb="material">' +
        modeBarHtml +
        '<div class="p7-toolbar">' +
          '<select id="wbmfMatSelect" class="df-tool-select" aria-label="Materials in mod"><option value="">New Material</option></select>' +
          '<button type="button" class="btn st-btn small" id="wbmfMatNewBtn">New</button>' +
          '<span class="spacer"></span>' +
          '<button type="button" class="btn st-btn small" id="wbmfMatSaveBtn">Save</button>' +
          '<button type="button" class="btn st-btn small" id="wbmfMatOpenBtn">View Decl</button>' +
          '<button type="button" class="btn st-btn small primary" id="wbmfMatCookBtn">Cook Material</button>' +
        '</div>' +
        '<div class="p7-pad-body">' +
          '<div class="st-section">' +
            '<div class="wbmf-grid">' +
              '<div class="wbmf-field"><label for="wbmfMatName">Material Name</label><input type="text" class="mono" id="wbmfMatName" value="' + escHtml(openMatStem) + '" placeholder="surface_name"></div>' +
              '<div class="wbmf-field"><label for="wbmfMatFamily">Shader Surface Type</label><select id="wbmfMatFamily">' + famOpts + '</select></div>' +
            '</div>' +
          '</div>' +
          '<div class="st-section">' +
            '<div class="st-section-head"><h3 class="st-section-title">Texture Maps &amp; HDR Emissive</h3></div>' +
            '<div class="wbmf-grid">' +
              '<div class="wbmf-field"><label for="wbmfMatAlbedo">Base Color / Cutout (.png, .tga)</label><input type="text" class="mono" id="wbmfMatAlbedo" placeholder=".studio/sources/textures/albedo.png"></div>' +
              '<div class="wbmf-field"><label for="wbmfMatNormal">Normal Map (.png, .tga)</label><input type="text" class="mono" id="wbmfMatNormal" placeholder=".studio/sources/textures/normal.png"></div>' +
              '<div class="wbmf-field"><label for="wbmfMatMR">Metallic &amp; Roughness (.png, .tga)</label><input type="text" class="mono" id="wbmfMatMR" placeholder=".studio/sources/textures/orm.png"></div>' +
              '<div class="wbmf-field"><label for="wbmfMatMask">Alpha Mask / Light Cookie</label><input type="text" class="mono" id="wbmfMatMask" placeholder=".studio/sources/textures/mask.png"></div>' +
            '</div>' +
            '<div class="wbmf-field" style="margin-top:6px;">' +
              '<label>Emissive Tint &amp; Intensity (color2 R, G, B, A)</label>' +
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
            toggleRowHtml('wbmfMatVT', 'Bake Streamed Virtual Texture (.vmtr / .mega2)', false) +
            '<details class="st-disclosure">' +
              '<summary>Animated video &amp; vector-field bindings</summary>' +
              '<div class="st-disclosure-body wbmf-grid" style="padding-top:8px;">' +
                '<div class="wbmf-field"><label for="wbmfMatVideo">Video Texture (.bk2)</label><div style="display:flex;gap:4px;"><input type="text" id="wbmfMatVideo" placeholder="video/uac/feed.bk2"><select id="wbmfMatVideoMode" style="width:82px;flex:none;"><option value="loop">Loop</option><option value="clamp">Play Once</option></select></div></div>' +
                '<div class="wbmf-field"><label for="wbmfMatFga">Light Projection / Vector Field</label><input type="text" id="wbmfMatFga" placeholder="lights/gaus"></div>' +
              '</div>' +
            '</details>' +
          '</div>' +
        '</div>' +
        '<div class="p7-strip"><span id="wbmfMatStatus">Hand-authored declaration comments preserved on cook.</span></div>' +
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

    function generateMaterialDecl() {
      var r = collectRecipe();
      return [
        '// Doomforge Material Declaration (materials/' + (r.name || 'custom_surface') + '.decl)',
        '{',
        '    stageprogram "' + r.shader_family + '"',
        '    color2 { ' + r.color2.join(', ') + ' }',
        (r.alphatest ? '    alphatest 0.5' : '    // opaque surface'),
        (r.twosided ? '    twosided yes' : '    twosided no'),
        '}',
        ''
      ].join('\n');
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
        if (!el.isConnected || !resp || !resp.ok || !resp.data) return;
        var d = resp.data;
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
        statusEl.textContent = 'Loaded ' + (d.decl_rel_path || nm);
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
      inName.focus();
    });

    q('#wbmfMatOpenBtn').addEventListener('click', function () {
      var nm = (selMat.value || inName.value || 'custom_surface').trim();
      var rel = 'materials/' + nm + '.decl';
      var txt = generateMaterialDecl();
      if (api && api.viewGeneratedCode) api.viewGeneratedCode(rel, txt, 'decl');
      else if (api && api.openFile) api.openFile(rel);
    });

    q('#wbmfMatSaveBtn').addEventListener('click', function () {
      var rec = collectRecipe();
      if (!rec.name) return;
      statusEl.textContent = 'Saving recipe...';
      callWbSerial(api, 'material', 'save_material_recipe', rec).then(function (resp) {
        if (!el.isConnected || !resp || !resp.ok) return;
        var d = resp.data || {};
        statusEl.textContent = 'Saved ' + (d.recipe_rel_path || rec.name);
        if (api.toast) api.toast('Saved material recipe ' + (d.name || rec.name), 'ok');
        refreshCatalog(d.name || rec.name);
      });
    });

    q('#wbmfMatCookBtn').addEventListener('click', function () {
      var rec = collectRecipe();
      if (!rec.name) return;
      statusEl.textContent = 'Cooking material...';
      callWbSerial(api, 'material', 'cook_material', rec).then(function (resp) {
        if (!el.isConnected || !resp || !resp.ok || !resp.data) return;
        var d = resp.data;
        if (d.auto_alphatest_applied) { chkAlpha.checked = true; chkTwo.checked = true; }
        statusEl.textContent = 'Cooked ' + (d.decl_rel_path || d.name);
        if (api.toast) api.toast('Cooked material ' + d.name, 'ok');
        if (api.requestViewportRefresh) api.requestViewportRefresh();
        refreshCatalog(d.name);
      });
    });

    Array.prototype.forEach.call(el.querySelectorAll('[data-msub]'), function (btn) {
      btn.addEventListener('click', function () {
        matSub = btn.getAttribute('data-msub') || 'single';
        renderMatShell();
      });
    });

    refreshCatalog('');
    }

    renderMatShell();
  }

  /* =========================================================================
   * Phase 7 Multi-Stage Emitter & 3D .fga Vector-Field FX Composer ('fx')
   * ========================================================================= */
  function buildFxTemplate(tplId) {
    if (tplId === 'plasma_muzzle_burst') {
      return {
        name: 'plasma_muzzle_burst',
        fgaName: 'plasma_radial',
        fgaPreset: 'radial_burst',
        fgaRes: 12,
        fgaForce: 210,
        fgaSwirl: 1.0,
        color2: [2.2, 3.6, 5.4],
        stages: [
          { id: 'st_1', type: 'FX_PARTICLE',    target: 'weapons/plasma_rifle/muzzle_sparks', delay: 0.0, duration: 0.35, count: 36, enabled: true },
          { id: 'st_2', type: 'FX_RIBBON',      target: 'ribbons/plasma_arc_trail',           delay: 0.0, duration: 0.45, count: 12, enabled: true },
          { id: 'st_3', type: 'FX_LIGHT',       target: 'lights/gaus',                        delay: 0.0, duration: 0.18, count: 1,  enabled: true },
          { id: 'st_4', type: 'FX_VECTORFIELD', target: 'radial_burst',                       delay: 0.0, duration: 0.40, count: 1,  enabled: true }
        ]
      };
    }
    if (tplId === 'hellfire_updraft') {
      return {
        name: 'hellfire_updraft',
        fgaName: 'hellfire_column',
        fgaPreset: 'updraft_column',
        fgaRes: 16,
        fgaForce: 165,
        fgaSwirl: 1.35,
        color2: [4.8, 1.6, 0.35],
        stages: [
          { id: 'st_1', type: 'FX_PARTICLE',    target: 'environment/hell/ember_plume',       delay: 0.0, duration: 2.4, count: 64, enabled: true },
          { id: 'st_2', type: 'FX_VECTORFIELD', target: 'updraft_column',                     delay: 0.0, duration: 2.4, count: 1,  enabled: true },
          { id: 'st_3', type: 'FX_DECAL',       target: 'textures/decals/scorch/scorch_01',   delay: 0.1, duration: 4.0, count: 1,  enabled: true },
          { id: 'st_4', type: 'FX_SOUND',       target: 'play_fire_column_loop',              delay: 0.0, duration: 2.4, count: 1,  enabled: true }
        ]
      };
    }
    if (tplId === 'gore_blood_mist') {
      return {
        name: 'gore_blood_mist',
        fgaName: 'gore_curl_field',
        fgaPreset: 'curl_turbulence',
        fgaRes: 12,
        fgaForce: 125,
        fgaSwirl: 1.6,
        color2: [1.8, 0.25, 0.2],
        stages: [
          { id: 'st_1', type: 'FX_PARTICLE',    target: 'gore/blood_burst_mist',              delay: 0.0, duration: 0.9, count: 52, enabled: true },
          { id: 'st_2', type: 'FX_DECAL',       target: 'textures/decals/blood/splat_01',     delay: 0.05, duration: 8.0, count: 3, enabled: true },
          { id: 'st_3', type: 'FX_VECTORFIELD', target: 'curl_turbulence',                    delay: 0.0, duration: 0.9, count: 1,  enabled: true }
        ]
      };
    }
    return {
      name: 'argent_vortex_portal',
      fgaName: 'argent_vortex',
      fgaPreset: 'vortex',
      fgaRes: 16,
      fgaForce: 160,
      fgaSwirl: 1.45,
      color2: [4.2, 1.8, 0.55],
      stages: [
        { id: 'st_1', type: 'FX_PARTICLE',    target: 'weapons/plasma_rifle/impact_default', delay: 0.0, duration: 1.8, count: 64, enabled: true },
        { id: 'st_2', type: 'FX_RIBBON',      target: 'ribbons/argent_spiral_trail',         delay: 0.0, duration: 1.8, count: 18, enabled: true },
        { id: 'st_3', type: 'FX_VECTORFIELD', target: 'vortex',                              delay: 0.0, duration: 1.8, count: 1,  enabled: true },
        { id: 'st_4', type: 'FX_LIGHT',       target: 'lights/gaus',                         delay: 0.0, duration: 1.4, count: 1,  enabled: true },
        { id: 'st_5', type: 'FX_SOUND',       target: 'play_argent_portal_hum',              delay: 0.0, duration: 1.8, count: 1,  enabled: true }
      ]
    };
  }

  function mountFxWorkbench(el, api) {
    if (!el) return;
    ensureStyles();

    var base = buildFxTemplate('vortex_portal_fga');
    var fxState = {
      templateId: 'vortex_portal_fga',
      fxCatalog: [],
      name: base.name,
      emitPrt: true,
      fgaName: base.fgaName,
      fgaPreset: base.fgaPreset,
      fgaRes: base.fgaRes,
      fgaForce: base.fgaForce,
      fgaSwirl: base.fgaSwirl,
      boundFga: '.studio/sources/vectorfields/argent_vortex.fga',
      color2: base.color2,
      stages: base.stages,
      selectedStageId: base.stages[0].id,
      addMenuOpen: false,
      stageSeq: 12,
      status: 'Compose multi-stage Particle/Ribbon/Light/Decal/Sound emitters & 3D .fga vector fields.'
    };

    function stageDefOf(typeId) {
      for (var i = 0; i < FX_STAGE_TYPES.length; i++) {
        if (FX_STAGE_TYPES[i].id === typeId) return FX_STAGE_TYPES[i];
      }
      return FX_STAGE_TYPES[0];
    }

    function selectedStage() {
      for (var i = 0; i < fxState.stages.length; i++) {
        if (fxState.stages[i].id === fxState.selectedStageId) return fxState.stages[i];
      }
      return fxState.stages[0] || null;
    }

    function computeFxPreviewData() {
      var arrows = [];
      var cols = 9, rows = 5;
      for (var gy = 0; gy < rows; gy++) {
        for (var gx = 0; gx < cols; gx++) {
          var nx = (gx / (cols - 1)) * 2 - 1;
          var ny = (gy / (rows - 1)) * 2 - 1;
          var v = evalVectorFieldAt(fxState.fgaPreset, nx, ny, 0.0, fxState.fgaForce, fxState.fgaSwirl);
          arrows.push({
            pos: [Number((nx * 96).toFixed(1)), Number((ny * 96).toFixed(1)), 32],
            vel: [Number(v[0].toFixed(1)), Number(v[1].toFixed(1)), Number(v[2].toFixed(1))]
          });
        }
      }
      var trails = [];
      for (var p = 0; p < 8; p++) {
        var ang = (p / 8) * Math.PI * 2;
        var px = Math.cos(ang) * 0.72;
        var py = Math.sin(ang) * 0.72;
        var pz = -0.5;
        var pts = [];
        for (var step = 0; step < 12; step++) {
          pts.push([Number((px * 96).toFixed(1)), Number((py * 96).toFixed(1)), Number(((pz + 0.6) * 80).toFixed(1))]);
          var vv = evalVectorFieldAt(fxState.fgaPreset, px, py, pz, 1.0, fxState.fgaSwirl);
          px = Math.max(-1.15, Math.min(1.15, px + vv[0] * 0.14));
          py = Math.max(-1.15, Math.min(1.15, py + vv[1] * 0.14));
          pz = Math.max(-0.8, Math.min(1.15, pz + vv[2] * 0.14));
        }
        trails.push(pts);
      }
      return {
        ok: true,
        effect: fxState.name,
        preset: fxState.fgaPreset,
        resolution: fxState.fgaRes,
        force: fxState.fgaForce,
        color2: fxState.color2,
        vectors: arrows,
        particles: trails
      };
    }

    var showFieldOverlay = false;

    function pushFxViewportOverlay() {
      var preview = computeFxPreviewData();
      if (!showFieldOverlay) return preview;
      var vp = window.DoomforgeViewport;
      if (vp && typeof vp.setComposerOverlay === 'function') {
        vp.setComposerOverlay('fx', preview);
      }
      if (api && api.post) {
        api.post({
          cmd: 'composerPreview',
          domain: 'fx',
          docJson: JSON.stringify(buildFxRecipe())
        });
      }
      return preview;
    }

    function generateAsciiFgaText() {
      var n = Math.max(4, Math.min(16, Math.round(fxState.fgaRes || 8)));
      var lines = [
        n + ', ' + n + ', ' + n + ',',
        '-128.0, -128.0, -128.0,',
        '128.0, 128.0, 128.0,'
      ];
      var maxSamples = Math.min(n * n * n, 512);
      var written = 0;
      for (var z = 0; z < n && written < maxSamples; z++) {
        for (var y = 0; y < n && written < maxSamples; y++) {
          for (var x = 0; x < n && written < maxSamples; x++) {
            var nx = (x / Math.max(1, n - 1)) * 2 - 1;
            var ny = (y / Math.max(1, n - 1)) * 2 - 1;
            var nz = (z / Math.max(1, n - 1)) * 2 - 1;
            var v = evalVectorFieldAt(fxState.fgaPreset, nx, ny, nz, fxState.fgaForce, fxState.fgaSwirl);
            lines.push(v[0].toFixed(2) + ', ' + v[1].toFixed(2) + ', ' + v[2].toFixed(2) + ',');
            written++;
          }
        }
      }
      return lines.join('\n') + '\n';
    }

    function generateFxDeclText() {
      var rec = buildFxRecipe();
      var stLines = rec.stages.map(function (s) {
        return '        stage "' + s.name + '" { type "' + s.type + '" delay ' + s.delay.toFixed(2) + ' duration ' + s.duration.toFixed(2) +
          (s.particle ? (' particle "' + s.particle + '"') : '') +
          (s.ribbon ? (' ribbon "' + s.ribbon + '"') : '') +
          (s.light_material ? (' light "' + s.light_material + '"') : '') +
          (s.material ? (' decal "' + s.material + '"') : '') +
          (s.sound ? (' sound "' + s.sound + '"') : '') + ' }';
      }).join('\n');
      return [
        '// Doomforge Phase 7 Multi-Stage FX & Vector-Field Declaration (effects/' + rec.name + '.decl)',
        '{',
        '    type "fx"',
        '    name "' + rec.name + '"',
        '    vectorFieldFga "' + (fxState.boundFga || ('.studio/sources/vectorfields/' + fxState.fgaName + '.fga')) + '"',
        '    glowPeakColor2 { ' + fxState.color2.map(function (c) { return Number(c).toFixed(2); }).join(', ') + ', 1.00 }',
        '    stages {',
        stLines,
        '    }',
        '}',
        ''
      ].join('\n');
    }

    function buildFxRecipe() {
      var c2Peak = [Number(fxState.color2[0] || 4.0), Number(fxState.color2[1] || 1.8), Number(fxState.color2[2] || 0.5), 1.0];
      var activeStages = fxState.stages.filter(function (s) { return s.enabled !== false; });
      if (!activeStages.length && fxState.stages[0]) activeStages = [fxState.stages[0]];

      var builtStages = activeStages.map(function (s, idx) {
        var mappedType = s.type === 'FX_VECTORFIELD' ? 'FX_PARTICLE' : s.type;
        var o = {
          name: mappedType.toLowerCase() + '_' + idx,
          type: mappedType,
          delay: Number(s.delay || 0),
          duration: Math.max(Number(s.duration || 0.5), 0.05)
        };
        var tgt = (s.target || '').trim();
        if (mappedType === 'FX_PARTICLE') {
          if (tgt && s.type !== 'FX_VECTORFIELD') o.particle = tgt;
        } else if (mappedType === 'FX_RENDERPARM') {
          o.parm = tgt || 'color2';
          o.keyframes = [
            { time: Number(s.delay || 0), duration: Math.max(Number(s.duration || 0.4) * 0.5, 0.05), color2: c2Peak },
            { time: Number(s.delay || 0) + Math.max(Number(s.duration || 0.4) * 0.5, 0.05), duration: Math.max(Number(s.duration || 0.4) * 0.5, 0.05), color2: [c2Peak[0] * 0.35, c2Peak[1] * 0.35, c2Peak[2] * 0.35, 1.0] }
          ];
        } else if (mappedType === 'FX_LIGHT') {
          o.light_material = tgt || 'lights/gaus';
          o.intensity = 4.5;
        } else if (mappedType === 'FX_SOUND') {
          o.sound = tgt || 'play_explosion_medium';
        } else if (mappedType === 'FX_MODEL') {
          o.model = tgt || 'models/fx/shockwave_ring.lwo';
        } else if (mappedType === 'FX_RIBBON') {
          o.ribbon = tgt || 'ribbons/plasma_trail';
        } else if (mappedType === 'FX_DECAL') {
          o.material = tgt || 'textures/decals/scorch/scorch_01';
        } else if (mappedType === 'FX_FLARE') {
          o.flare = tgt || 'flares/argent_glow';
        } else if (mappedType === 'FX_HURT_TRIGGER') {
          o.damage_decl = tgt || 'damage/hazard/fire';
        }
        return o;
      });

      var rec = {
        name: fxState.name,
        emit_particle_decl: !!fxState.emitPrt,
        vectorfield_fga: fxState.boundFga,
        stages: builtStages
      };
      if (fxState.emitPrt) {
        rec.particle_system = {
          particle_name: fxState.name,
          count: 48,
          lifetime: 1.25,
          speed: 72.0,
          vectorfield_fga: fxState.boundFga
        };
      }
      return rec;
    }

    function renderVectorFieldSvg(preview) {
      var vw = 440, vh = 158;
      var cx = vw * 0.5, cy = vh * 0.52;
      var parts = [];
      parts.push('<line x1="16" y1="' + cy.toFixed(1) + '" x2="' + (vw - 16) + '" y2="' + cy.toFixed(1) + '" stroke="var(--border)" stroke-width="1" />');
      parts.push('<line x1="' + cx.toFixed(1) + '" y1="12" x2="' + cx.toFixed(1) + '" y2="' + (vh - 12) + '" stroke="var(--border)" stroke-width="1" />');

      /* Flowing particle ribbon trails */
      (preview.particles || []).forEach(function (trail, ti) {
        var d = trail.map(function (pt, i) {
          var sx = cx + pt[0] * 1.65;
          var sy = cy + pt[1] * 0.55 - (pt[2] - 36) * 0.42;
          return (i === 0 ? 'M ' : 'L ') + sx.toFixed(1) + ' ' + sy.toFixed(1);
        }).join(' ');
        parts.push('<path d="' + d + '" fill="none" stroke="' + (ti % 2 === 0 ? 'var(--asset-violet)' : 'var(--asset-rust)') + '" stroke-width="1.5" opacity="0.82" />');
      });

      /* Velocity field arrows */
      (preview.vectors || []).forEach(function (a) {
        var sx = cx + a.pos[0] * 1.75;
        var sy = cy + a.pos[1] * 0.62;
        var scale = 0.085;
        var ex = sx + a.vel[0] * scale;
        var ey = sy + (a.vel[1] * 0.5 - a.vel[2] * 0.65) * scale;
        var ang = Math.atan2(ey - sy, ex - sx);
        var hx1 = ex - 4.5 * Math.cos(ang - 0.55);
        var hy1 = ey - 4.5 * Math.sin(ang - 0.55);
        var hx2 = ex - 4.5 * Math.cos(ang + 0.55);
        var hy2 = ey - 4.5 * Math.sin(ang + 0.55);
        parts.push('<line x1="' + sx.toFixed(1) + '" y1="' + sy.toFixed(1) + '" x2="' + ex.toFixed(1) + '" y2="' + ey.toFixed(1) + '" stroke="var(--accent)" stroke-width="1.35" />');
        parts.push('<polyline points="' + hx1.toFixed(1) + ',' + hy1.toFixed(1) + ' ' + ex.toFixed(1) + ',' + ey.toFixed(1) + ' ' + hx2.toFixed(1) + ',' + hy2.toFixed(1) + '" fill="none" stroke="var(--accent)" stroke-width="1.35" />');
      });

      parts.push('<text x="12" y="14" fill="var(--muted)" font-size="9.5" font-family="Consolas, monospace">.fga ' +
        escHtml(fxState.fgaPreset) + ' (' + fxState.fgaRes + '^3 grid | force ' + fxState.fgaForce + ' | swirl ' + fxState.fgaSwirl.toFixed(2) + ')</text>');

      return '<svg class="p7-vis-svg" id="wbmfVectorFieldSvg" viewBox="0 0 ' + vw + ' ' + vh + '" preserveAspectRatio="none">' + parts.join('') + '</svg>';
    }

    function refreshFxCatalog() {
      if (api && api.post) api.post({ cmd: 'composerList', domain: 'fx' });
      callWbSerial(api, 'fx', 'list_fx', {}).then(function (resp) {
        if (!el.isConnected || !resp || !resp.ok || !resp.data) return;
        fxState.fxCatalog = (resp.data.fx || []).map(function (f) { return f.name; });
        render();
      });
    }

    function render() {
      if (!el.isConnected) return;
      var preview = pushFxViewportOverlay();
      var catList = fxState.fxCatalog.slice();
      if (catList.indexOf(fxState.name) < 0) catList.unshift(fxState.name);

      var tplOpts = [
        ['vortex_portal_fga',   'Vortex Portal (.fga)'],
        ['plasma_muzzle_burst', 'Plasma Muzzle Burst'],
        ['hellfire_updraft',    'Hellfire Updraft'],
        ['gore_blood_mist',     'Gore Blood Mist']
      ].map(function (t) {
        return '<option value="' + t[0] + '"' + (fxState.templateId === t[0] ? ' selected' : '') + '>' + escHtml(t[1]) + '</option>';
      }).join('');

      var addStageMenu = ['FX_PARTICLE', 'FX_RIBBON', 'FX_LIGHT', 'FX_DECAL', 'FX_SOUND', 'FX_VECTORFIELD'].map(function (tid) {
        var sd = stageDefOf(tid);
        return '<button type="button" role="menuitem" data-add-fxst="' + tid + '">' +
          iconUse(sd.icon, sd.tone) + '<span>' + escHtml(sd.label) + '</span></button>';
      }).join('');

      var stagesHtml = fxState.stages.map(function (st, idx) {
        var sd = stageDefOf(st.type);
        var sel = (st.id === fxState.selectedStageId);
        return '<div class="p7-outliner-row' + (sel ? ' selected' : '') + (st.enabled === false ? ' is-hidden' : '') + '" data-sel-fxst="' + escHtml(st.id) + '">' +
          iconUse(sd.icon, sd.tone) +
          '<span class="p7-outliner-name"><b>' + escHtml(sd.label) + '</b> <span class="mono muted">' + escHtml(st.target || '') + '</span></span>' +
          '<span class="p7-outliner-meta">' + Number(st.delay || 0).toFixed(2) + 's / ' + Number(st.duration || 1).toFixed(2) + 's</span>' +
          '<button type="button" class="p7-mini-btn" data-mv-fxst="' + idx + '" data-dir="-1" title="Move stage up">' + iconUse('arrow-up') + '</button>' +
          '<button type="button" class="p7-mini-btn" data-mv-fxst="' + idx + '" data-dir="1" title="Move stage down">' + iconUse('arrow-down') + '</button>' +
          '<button type="button" class="p7-mini-btn' + (st.enabled !== false ? ' on' : '') + '" data-en-fxst="' + escHtml(st.id) + '" title="Enable/disable stage">' + iconUse(st.enabled !== false ? 'eye' : 'eye-off') + '</button>' +
          '<button type="button" class="p7-mini-btn" data-del-fxst="' + escHtml(st.id) + '" title="Delete stage">' + iconUse('trash-2') + '</button>' +
        '</div>';
      }).join('');

      var selSt = selectedStage();
      var stInspHtml = '';
      if (selSt) {
        stInspHtml = [
          '<div class="p7-pg">',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Stage Type &amp; Timing</div>',
          '    <div class="p7-pg-ctl">',
          '      <select id="wbmf-st-type">' + FX_STAGE_TYPES.map(function (t) { return '<option value="' + t.id + '"' + (selSt.type === t.id ? ' selected' : '') + '>' + escHtml(t.label) + '</option>'; }).join('') + '</select>',
          '      <input type="number" class="mono" id="wbmf-st-delay" step="0.05" value="' + Number(selSt.delay || 0) + '" style="max-width:58px;" title="Start delay (s)">',
          '      <input type="number" class="mono" id="wbmf-st-dur" step="0.1" value="' + Number(selSt.duration || 1.0) + '" style="max-width:58px;" title="Duration (s)">',
          '    </div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Stage Asset / Target</div>',
          '    <div class="p7-pg-ctl"><input type="text" class="mono" id="wbmf-st-target" value="' + escHtml(selSt.target || '') + '"></div>',
          '  </div>',
          '</div>'
        ].join('\n');
      }

      el.innerHTML = [
        '<div class="p7-studio wbmf-root" data-wb="fx">',
        '  <div class="p7-toolbar">',
        '    <input type="text" class="mono" id="wbmfFxName" list="wbmfFxList" value="' + escHtml(fxState.name) + '" style="width:124px;" title="Effect slug">',
        '    <datalist id="wbmfFxList">' + catList.map(function (n) { return '<option value="' + escHtml(n) + '"></option>'; }).join('') + '</datalist>',
        '    <select id="wbmfFxTplSel" class="df-tool-select" title="FX &amp; Vector-Field starter">' + tplOpts + '</select>',
        '    <span class="spacer"></span>',
        '    <button type="button" class="btn st-btn small" id="wbmfFxViewFgaBtn" title="Open generated ASCII .fga 3D vector field in Code tab">View .fga</button>',
        '    <button type="button" class="btn st-btn small" id="wbmfFxOpenBtn" title="Open generated effects/*.decl in Code tab">View Decl</button>',
        '    <button type="button" class="btn st-btn small primary" id="wbmfFxCookBtn">Compile FX</button>',
        '  </div>',

        /* 3D .fga Vector-Field & Particle Flow Stage */
        '<div class="p7-cat-head">' + iconUse('wind', 'ab-blue') + '<span>3D .fga Vector-Field &amp; Particle Flow</span><span class="p7-cat-meta"><button type="button" class="btn st-btn small" id="wbmfFgaBakeBtn">Bake .fga</button></span></div>',
        '<div class="p7-stage wbmf-fga-stage" id="wbmfFgaWrap">' + renderVectorFieldSvg(preview) + '</div>',

        '<div class="p7-pg">',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Field Name &amp; Motion</div>',
        '    <div class="p7-pg-ctl">',
        '      <input type="text" class="mono" id="wbmfFgaName" value="' + escHtml(fxState.fgaName) + '">',
        '      <select id="wbmfFgaPreset">' + FGA_PRESETS.map(function (p) { return '<option value="' + p.id + '"' + (fxState.fgaPreset === p.id ? ' selected' : '') + '>' + escHtml(p.label) + '</option>'; }).join('') + '</select>',
        '    </div>',
        '  </div>',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Force &amp; Swirl / Curl</div>',
        '    <div class="p7-pg-ctl">',
        '      <input type="range" id="wbmfFgaIntensity" min="20" max="360" step="5" value="' + fxState.fgaForce + '">',
        '      <input type="range" id="wbmfFgaSwirl" min="0.2" max="2.5" step="0.05" value="' + fxState.fgaSwirl + '">',
        '      <span class="p7-unit" id="wbmfFgaForceLbl">' + fxState.fgaForce + 'u/s</span>',
        '    </div>',
        '  </div>',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Grid Res &amp; HDR Glow</div>',
        '    <div class="p7-pg-ctl">',
        '      <input type="number" class="mono" id="wbmfFgaRes" min="4" max="32" value="' + fxState.fgaRes + '" style="max-width:48px;" title="3D grid resolution N^3">',
        '      <input type="number" class="mono" id="wbmfFxC2R" step="0.2" value="' + fxState.color2[0] + '" title="Peak Red">',
        '      <input type="number" class="mono" id="wbmfFxC2G" step="0.2" value="' + fxState.color2[1] + '" title="Peak Green">',
        '      <input type="number" class="mono" id="wbmfFxC2B" step="0.2" value="' + fxState.color2[2] + '" title="Peak Blue">',
        '    </div>',
        '  </div>',
        '</div>',

        /* Multi-Stage Emitter Stack */
        '<div class="p7-cat-head">' +
          iconUse('sparkles', 'ab-violet') + '<span>Multi-Stage Emitter Stack</span>' +
          '<span class="p7-cat-meta">' +
            '<div class="df-menu-anchor">' +
              '<button type="button" class="btn st-btn small" id="wbmfFxAddStageBtn" aria-haspopup="menu" aria-expanded="' + (fxState.addMenuOpen ? 'true' : 'false') + '">+ Add Stage</button>' +
              '<div class="menu-popup df-menu-popup wbmf-add-pop" id="wbmfFxAddMenu" role="menu"' + (fxState.addMenuOpen ? '' : ' hidden') + '>' + addStageMenu + '</div>' +
            '</div>' +
          '</span>' +
        '</div>',
        '<div class="p7-outliner" style="max-height:132px;">' + stagesHtml + '</div>',
        stInspHtml,

        '  <div class="p7-strip"><span id="wbmfFxStatus">' + escHtml(fxState.status) + '</span></div>',
        '</div>'
      ].join('\n');

      bindFxEvents();
    }

    function bindFxEvents() {
      var q = function (s) { return el.querySelector(s); };

      var nameInp = q('#wbmfFxName');
      if (nameInp) {
        nameInp.addEventListener('change', function () {
          var nm = nameInp.value.trim();
          if (!nm) return;
          fxState.name = nm;
          callWbSerial(api, 'fx', 'inspect_fx', { name: nm }).then(function (resp) {
            if (!el.isConnected || !resp || !resp.ok || !resp.data) return;
            var r = resp.data.recipe;
            if (r && Array.isArray(r.stages) && r.stages.length) {
              fxState.boundFga = r.vectorfield_fga || fxState.boundFga;
              fxState.stages = r.stages.map(function (s, idx) {
                return {
                  id: 'st_loaded_' + idx,
                  type: s.type || 'FX_PARTICLE',
                  target: s.particle || s.ribbon || s.light_material || s.material || s.sound || s.parm || '',
                  delay: Number(s.delay || 0),
                  duration: Number(s.duration || 1.0),
                  enabled: true
                };
              });
              fxState.selectedStageId = fxState.stages[0].id;
              render();
            }
          });
        });
      }

      var tplSel = q('#wbmfFxTplSel');
      if (tplSel) {
        tplSel.addEventListener('change', function () {
          fxState.templateId = tplSel.value;
          var t = buildFxTemplate(fxState.templateId);
          fxState.name = t.name;
          fxState.fgaName = t.fgaName;
          fxState.fgaPreset = t.fgaPreset;
          fxState.fgaRes = t.fgaRes;
          fxState.fgaForce = t.fgaForce;
          fxState.fgaSwirl = t.fgaSwirl;
          fxState.color2 = t.color2;
          fxState.stages = t.stages;
          fxState.selectedStageId = t.stages[0].id;
          fxState.boundFga = '.studio/sources/vectorfields/' + t.fgaName + '.fga';
          if (api && api.post) {
            api.post({ cmd: 'composerInit', domain: 'fx', name: fxState.name, templateId: fxState.templateId });
          }
          fxState.status = 'Loaded ' + fxState.name + ' multi-stage FX & vector-field preset.';
          render();
        });
      }

      var viewFgaBtn = q('#wbmfFxViewFgaBtn');
      if (viewFgaBtn) {
        viewFgaBtn.addEventListener('click', function () {
          var rel = fxState.boundFga || ('.studio/sources/vectorfields/' + fxState.fgaName + '.fga');
          var txt = generateAsciiFgaText();
          if (api && api.viewGeneratedCode) api.viewGeneratedCode(rel, txt, 'text');
          else if (api && api.openFile) api.openFile(rel, txt);
        });
      }

      var viewDeclBtn = q('#wbmfFxOpenBtn');
      if (viewDeclBtn) {
        viewDeclBtn.addEventListener('click', function () {
          var rel = 'effects/' + fxState.name + '.decl';
          var txt = generateFxDeclText();
          if (api && api.viewGeneratedCode) api.viewGeneratedCode(rel, txt, 'decl');
          else if (api && api.openFile) api.openFile(rel, txt);
        });
      }

      var syncFieldLive = function () {
        if (q('#wbmfFgaName')) fxState.fgaName = q('#wbmfFgaName').value.trim() || fxState.fgaName;
        if (q('#wbmfFgaPreset')) fxState.fgaPreset = q('#wbmfFgaPreset').value;
        if (q('#wbmfFgaIntensity')) fxState.fgaForce = Number(q('#wbmfFgaIntensity').value) || 140;
        if (q('#wbmfFgaSwirl')) fxState.fgaSwirl = Number(q('#wbmfFgaSwirl').value) || 1.0;
        if (q('#wbmfFgaRes')) fxState.fgaRes = Math.max(4, Math.min(32, Number(q('#wbmfFgaRes').value) || 16));
        if (q('#wbmfFxC2R')) fxState.color2 = [numVal(q('#wbmfFxC2R'), 4.0), numVal(q('#wbmfFxC2G'), 1.8), numVal(q('#wbmfFxC2B'), 0.5)];
        if (q('#wbmfFgaForceLbl')) q('#wbmfFgaForceLbl').textContent = fxState.fgaForce + 'u/s';
        fxState.boundFga = '.studio/sources/vectorfields/' + fxState.fgaName + '.fga';
        var pv = pushFxViewportOverlay();
        var wrap = q('#wbmfFgaWrap');
        if (wrap) wrap.innerHTML = renderVectorFieldSvg(pv);
      };

      ['#wbmfFgaIntensity', '#wbmfFgaSwirl'].forEach(function (sid) {
        var sl = q(sid);
        if (sl) sl.addEventListener('input', syncFieldLive);
      });
      ['#wbmfFgaName', '#wbmfFgaPreset', '#wbmfFgaRes', '#wbmfFxC2R', '#wbmfFxC2G', '#wbmfFxC2B'].forEach(function (sid) {
        var inp = q(sid);
        if (inp) inp.addEventListener('change', syncFieldLive);
      });

      var bakeFgaBtn = q('#wbmfFgaBakeBtn');
      if (bakeFgaBtn) {
        bakeFgaBtn.addEventListener('click', function () {
          syncFieldLive();
          callWbSerial(api, 'fx', 'cook_vectorfield_fga', {
            name: fxState.fgaName,
            preset: fxState.fgaPreset,
            resolution: [fxState.fgaRes, fxState.fgaRes, fxState.fgaRes],
            bounds_min: [-128, -128, -128],
            bounds_max: [128, 128, 128],
            intensity: fxState.fgaForce
          }).then(function (resp) {
            if (!el.isConnected) return;
            if (resp && resp.ok && resp.data) {
              fxState.boundFga = resp.data.rel_path || fxState.boundFga;
              fxState.status = 'Baked 3D ASCII vector field ' + fxState.boundFga;
              if (api.toast) api.toast('Baked vector field ' + fxState.fgaName, 'ok');
            } else {
              fxState.status = 'Prepared 3D ASCII vector field ' + fxState.boundFga;
            }
            render();
          });
        });
      }

      var addBtn = q('#wbmfFxAddStageBtn');
      if (addBtn) {
        addBtn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          fxState.addMenuOpen = !fxState.addMenuOpen;
          render();
        });
      }

      Array.prototype.forEach.call(el.querySelectorAll('[data-add-fxst]'), function (btn) {
        btn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          var tid = btn.getAttribute('data-add-fxst');
          var sd = stageDefOf(tid);
          var id = 'st_' + (++fxState.stageSeq);
          fxState.stages.push({
            id: id,
            type: tid,
            target: tid === 'FX_VECTORFIELD' ? fxState.fgaPreset : sd.defTarget,
            delay: 0.0,
            duration: 1.2,
            enabled: true
          });
          fxState.selectedStageId = id;
          fxState.addMenuOpen = false;
          render();
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-sel-fxst]'), function (row) {
        row.addEventListener('click', function () {
          fxState.selectedStageId = row.getAttribute('data-sel-fxst');
          fxState.addMenuOpen = false;
          render();
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-mv-fxst]'), function (btn) {
        btn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          var idx = Number(btn.getAttribute('data-mv-fxst'));
          var dir = Number(btn.getAttribute('data-dir'));
          var dst = idx + dir;
          if (dst < 0 || dst >= fxState.stages.length) return;
          var tmp = fxState.stages[idx];
          fxState.stages[idx] = fxState.stages[dst];
          fxState.stages[dst] = tmp;
          render();
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-en-fxst]'), function (btn) {
        btn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          var id = btn.getAttribute('data-en-fxst');
          fxState.stages.forEach(function (s) { if (s.id === id) s.enabled = (s.enabled === false); });
          render();
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-del-fxst]'), function (btn) {
        btn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          var id = btn.getAttribute('data-del-fxst');
          if (fxState.stages.length <= 1) return;
          fxState.stages = fxState.stages.filter(function (s) { return s.id !== id; });
          if (fxState.selectedStageId === id) fxState.selectedStageId = fxState.stages[0].id;
          render();
        });
      });

      var commitStageEdits = function () {
        var st = selectedStage();
        if (!st) return;
        if (q('#wbmf-st-type')) st.type = q('#wbmf-st-type').value;
        if (q('#wbmf-st-delay')) st.delay = Math.max(0, Number(q('#wbmf-st-delay').value) || 0);
        if (q('#wbmf-st-dur')) st.duration = Math.max(0.05, Number(q('#wbmf-st-dur').value) || 0.5);
        if (q('#wbmf-st-target')) st.target = q('#wbmf-st-target').value;
        if (st.type === 'FX_VECTORFIELD' && FGA_PRESETS.some(function (p) { return p.id === st.target; })) {
          fxState.fgaPreset = st.target;
        }
        render();
      };
      ['#wbmf-st-type', '#wbmf-st-delay', '#wbmf-st-dur', '#wbmf-st-target'].forEach(function (sid) {
        var inp = q(sid);
        if (inp) inp.addEventListener('change', commitStageEdits);
      });

      var cookFxBtn = q('#wbmfFxCookBtn');
      if (cookFxBtn) {
        cookFxBtn.addEventListener('click', function () {
          var rec = buildFxRecipe();
          if (api && api.post) {
            api.post({
              cmd: 'composerSaveCompile',
              domain: 'fx',
              relPath: '.studio/fx/' + fxState.name + '.fx.json',
              content: JSON.stringify({
                schema: 'doomforge.fx/1',
                name: fxState.name,
                fga: { name: fxState.fgaName, preset: fxState.fgaPreset, res: fxState.fgaRes, force: fxState.fgaForce, swirl: fxState.fgaSwirl },
                color2: fxState.color2,
                stages: fxState.stages
              }, null, 2)
            });
          }
          if (!api || !api.getModDir || !api.getModDir()) {
            fxState.status = 'Prepared FX declaration & .fga vector field for ' + fxState.name + '.';
            render();
            return;
          }
          fxState.status = 'Compiling .fga vector field + effect declaration...';
          render();
          callWbSerial(api, 'fx', 'cook_vectorfield_fga', {
            name: fxState.fgaName,
            preset: fxState.fgaPreset,
            resolution: [fxState.fgaRes, fxState.fgaRes, fxState.fgaRes],
            bounds_min: [-128, -128, -128],
            bounds_max: [128, 128, 128],
            intensity: fxState.fgaForce
          }).then(function (fresp) {
            if (fresp && fresp.ok && fresp.data && fresp.data.rel_path) {
              fxState.boundFga = fresp.data.rel_path;
              rec.vectorfield_fga = fxState.boundFga;
              if (rec.particle_system) rec.particle_system.vectorfield_fga = fxState.boundFga;
            }
            return callWbSerial(api, 'fx', 'cook_fx', rec);
          }).then(function (resp) {
            if (!el.isConnected) return;
            if (resp && resp.ok && resp.data) {
              fxState.status = 'Compiled ' + resp.data.decl_rel_path + ' + ' + fxState.boundFga;
              if (api.toast) api.toast('Compiled FX ' + resp.data.name, 'ok');
              if (api.requestViewportRefresh) api.requestViewportRefresh();
              refreshFxCatalog();
            } else {
              fxState.status = 'Effect compile failed.';
              render();
            }
          });
        });
      }
    }

    render();
    refreshFxCatalog();
  }

  window.DfWorkbenches.material = { mount: mountMaterialWorkbench };
  window.DfWorkbenches.fx = { mount: mountFxWorkbench };
})();
