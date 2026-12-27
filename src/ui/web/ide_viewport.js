/* ide_viewport.js -- Hardware-accelerated 60-144 FPS WebGL2 3D viewport renderer
 * consuming compact DFVS v1 scene buffers from C++ (/api/viewport.scene, fetched
 * once per targetAsset or world/composer mutation -- zero HTTP fetches during
 * camera orbit, pan, zoom, walk, turntable, shading pass changes, or overlay toggles).
 * Falls back to 2D /api/viewport.rgba ONLY if WebGL2 context creation returns null.
 * Supports camera presets (Perspective, Front, Right, Top, Walk 83u Eye), all 10
 * shading passes, analytic fwidth() anti-aliased ground grid & XYZ axes, corner
 * orientation triad, spatial gizmo picking/dragging, 6-face CSG brush extrusion,
 * live 3D terrain sculpting, and timeline pose articulation.
 * Pure 7-bit ASCII.
 */
var DfIdeViewport = (function () {
  'use strict';

  var PASS_NAMES = {
    0: 'Lit PBR',
    1: 'Alpha & Backface',
    2: 'Emissive',
    3: 'Collision',
    4: 'AI Nav',
    5: 'UV Checker',
    6: 'Base Color',
    7: 'Normals',
    8: 'Roughness',
    9: 'Hit Zones'
  };

  var CAMERA_PRESETS = {
    perspective: { label: 'Perspective',    yaw: -41.0, pitch: 20.0, fov: 50.0, dist: 148.0, worldDist: 1480.0, worldFov: 52.0 },
    front:       { label: 'Front',          yaw: 0.0,   pitch: 0.0,  fov: 18.0, dist: 420.0, worldDist: 3200.0, worldFov: 22.0 },
    right:       { label: 'Right',          yaw: -90.0, pitch: 0.0,  fov: 18.0, dist: 420.0, worldDist: 3200.0, worldFov: 22.0 },
    top:         { label: 'Top',            yaw: -90.0, pitch: 89.0, fov: 18.0, dist: 460.0, worldDist: 3600.0, worldFov: 22.0 },
    walk:        { label: 'Walk (83u Eye)', yaw: 35.0,  pitch: -3.0, fov: 90.0, dist: 160.0, worldDist: 160.0,  worldFov: 90.0 }
  };

  var DOOM_EYE_HEIGHT = 83.0;
  var DFVS_MAGIC = 0x53564644; /* "DFVS" LE */
  var activeInstance = null;

  function postHost(payload) {
    if (window.chrome && window.chrome.webview && window.chrome.webview.postMessage) {
      window.chrome.webview.postMessage(payload);
      return true;
    }
    return false;
  }

  function isEditableTarget(el) {
    if (!el || !el.tagName) return false;
    var tag = el.tagName.toLowerCase();
    if (tag === 'input' || tag === 'textarea' || tag === 'select') return true;
    return !!el.isContentEditable;
  }

  /* -------------------------------------------------------------------------
   * Minimal Column-Major 4x4 Matrix Helpers (WebGL / GLSL convention)
   * ------------------------------------------------------------------------- */
  function mat4Identity() {
    var m = new Float32Array(16);
    m[0] = 1.0; m[5] = 1.0; m[10] = 1.0; m[15] = 1.0;
    return m;
  }

  function mat4Mul(a, b) {
    var out = new Float32Array(16);
    for (var c = 0; c < 4; c++) {
      var b0 = b[c * 4 + 0], b1 = b[c * 4 + 1], b2 = b[c * 4 + 2], b3 = b[c * 4 + 3];
      out[c * 4 + 0] = a[0] * b0 + a[4] * b1 + a[8]  * b2 + a[12] * b3;
      out[c * 4 + 1] = a[1] * b0 + a[5] * b1 + a[9]  * b2 + a[13] * b3;
      out[c * 4 + 2] = a[2] * b0 + a[6] * b1 + a[10] * b2 + a[14] * b3;
      out[c * 4 + 3] = a[3] * b0 + a[7] * b1 + a[11] * b2 + a[15] * b3;
    }
    return out;
  }

  function mat4LookAtZUp(eye, target) {
    var fx = target[0] - eye[0], fy = target[1] - eye[1], fz = target[2] - eye[2];
    var fl = Math.hypot(fx, fy, fz);
    if (fl < 1e-5) { fx = 0.0; fy = 1.0; fz = 0.0; }
    else { fx /= fl; fy /= fl; fz /= fl; }

    var ux = 0.0, uy = 0.0, uz = 1.0;
    if (Math.abs(fz) > 0.999) { ux = 0.0; uy = 1.0; uz = 0.0; }

    /* right = normalize(cross(f, up)) */
    var rx = fy * uz - fz * uy;
    var ry = fz * ux - fx * uz;
    var rz = fx * uy - fy * ux;
    var rl = Math.hypot(rx, ry, rz);
    if (rl < 1e-5) { rx = 1.0; ry = 0.0; rz = 0.0; }
    else { rx /= rl; ry /= rl; rz /= rl; }

    /* u = cross(r, f) */
    var vx = ry * fz - rz * fy;
    var vy = rz * fx - rx * fz;
    var vz = rx * fy - ry * fx;

    var m = new Float32Array(16);
    m[0] = rx;  m[4] = ry;  m[8]  = rz;  m[12] = -(rx * eye[0] + ry * eye[1] + rz * eye[2]);
    m[1] = vx;  m[5] = vy;  m[9]  = vz;  m[13] = -(vx * eye[0] + vy * eye[1] + vz * eye[2]);
    m[2] = -fx; m[6] = -fy; m[10] = -fz; m[14] =  (fx * eye[0] + fy * eye[1] + fz * eye[2]);
    m[3] = 0.0; m[7] = 0.0; m[11] = 0.0; m[15] = 1.0;
    return m;
  }

  function mat4Perspective(fovYDeg, aspect, nearZ, farZ) {
    var f = 1.0 / Math.tan((fovYDeg * Math.PI / 180.0) * 0.5);
    var nf = 1.0 / (nearZ - farZ);
    var m = new Float32Array(16);
    m[0] = f / Math.max(0.1, aspect);
    m[5] = f;
    m[10] = (farZ + nearZ) * nf;
    m[11] = -1.0;
    m[14] = (2.0 * farZ * nearZ) * nf;
    return m;
  }

  function mat4Invert(m) {
    var inv = new Float32Array(16);
    inv[0] = m[5]  * m[10] * m[15] - m[5]  * m[11] * m[14] - m[9]  * m[6]  * m[15] +
             m[9]  * m[7]  * m[14] + m[13] * m[6]  * m[11] - m[13] * m[7]  * m[10];
    inv[4] = -m[4]  * m[10] * m[15] + m[4]  * m[11] * m[14] + m[8]  * m[6]  * m[15] -
              m[8]  * m[7]  * m[14] - m[12] * m[6]  * m[11] + m[12] * m[7]  * m[10];
    inv[8] = m[4]  * m[9] * m[15] - m[4]  * m[11] * m[13] - m[8]  * m[5] * m[15] +
             m[8]  * m[7] * m[13] + m[12] * m[5] * m[11] - m[12] * m[7] * m[9];
    inv[12] = -m[4]  * m[9] * m[14] + m[4]  * m[10] * m[13] + m[8]  * m[5] * m[14] -
               m[8]  * m[6] * m[13] - m[12] * m[5] * m[10] + m[12] * m[6] * m[9];
    inv[1] = -m[1]  * m[10] * m[15] + m[1]  * m[11] * m[14] + m[9]  * m[2] * m[15] -
              m[9]  * m[3] * m[14] - m[13] * m[2] * m[11] + m[13] * m[3] * m[10];
    inv[5] = m[0]  * m[10] * m[15] - m[0]  * m[11] * m[14] - m[8]  * m[2] * m[15] +
             m[8]  * m[3] * m[14] + m[12] * m[2] * m[11] - m[12] * m[3] * m[10];
    inv[9] = -m[0]  * m[9] * m[15] + m[0]  * m[11] * m[13] + m[8]  * m[1] * m[15] -
              m[8]  * m[3] * m[13] - m[12] * m[1] * m[11] + m[12] * m[3] * m[9];
    inv[13] = m[0]  * m[9] * m[14] - m[0]  * m[10] * m[13] - m[8]  * m[1] * m[14] +
              m[8]  * m[2] * m[13] + m[12] * m[1] * m[10] - m[12] * m[2] * m[9];
    inv[2] = m[1]  * m[6] * m[15] - m[1]  * m[7] * m[14] - m[5]  * m[2] * m[15] +
             m[5]  * m[3] * m[14] + m[13] * m[2] * m[7] - m[13] * m[3] * m[6];
    inv[6] = -m[0]  * m[6] * m[15] + m[0]  * m[7] * m[14] + m[4]  * m[2] * m[15] -
              m[4]  * m[3] * m[14] - m[12] * m[2] * m[7] + m[12] * m[3] * m[6];
    inv[10] = m[0]  * m[5] * m[15] - m[0]  * m[7] * m[13] - m[4]  * m[1] * m[15] +
              m[4]  * m[3] * m[13] + m[12] * m[1] * m[7] - m[12] * m[3] * m[5];
    inv[14] = -m[0]  * m[5] * m[14] + m[0]  * m[6] * m[13] + m[4]  * m[1] * m[14] -
               m[4]  * m[2] * m[13] - m[12] * m[1] * m[6] + m[12] * m[2] * m[5];
    inv[3] = -m[1] * m[6] * m[11] + m[1] * m[7] * m[10] + m[5] * m[2] * m[11] -
              m[5] * m[3] * m[10] - m[9] * m[2] * m[7] + m[9] * m[3] * m[6];
    inv[7] = m[0] * m[6] * m[11] - m[0] * m[7] * m[10] - m[4] * m[2] * m[11] +
             m[4] * m[3] * m[10] + m[8] * m[2] * m[7] - m[8] * m[3] * m[6];
    inv[11] = -m[0] * m[5] * m[11] + m[0] * m[7] * m[9] + m[4] * m[1] * m[11] -
               m[4] * m[3] * m[9] - m[8] * m[1] * m[7] + m[8] * m[3] * m[5];
    inv[15] = m[0] * m[5] * m[10] - m[0] * m[6] * m[9] - m[4] * m[1] * m[10] +
              m[4] * m[2] * m[9] + m[8] * m[1] * m[6] - m[8] * m[2] * m[5];

    var det = m[0] * inv[0] + m[1] * inv[4] + m[2] * inv[8] + m[3] * inv[12];
    if (Math.abs(det) < 1e-12) return mat4Identity();
    det = 1.0 / det;
    for (var i = 0; i < 16; i++) inv[i] *= det;
    return inv;
  }

  /* -------------------------------------------------------------------------
   * GLSL ES 3.0 Shader Sources
   * ------------------------------------------------------------------------- */
  var STAGE_VS = [
    '#version 300 es',
    'precision highp float;',
    'out vec2 vNdc;',
    'void main() {',
    '  vec2 p = vec2((gl_VertexID == 1) ? 3.0 : -1.0, (gl_VertexID == 2) ? 3.0 : -1.0);',
    '  vNdc = p;',
    '  gl_Position = vec4(p, 0.999999, 1.0);',
    '}'
  ].join('\n');

  var STAGE_FS = [
    '#version 300 es',
    'precision highp float;',
    'in vec2 vNdc;',
    'uniform mat4 uViewProj;',
    'uniform mat4 uInvViewProj;',
    'uniform int uShowGrid;',
    'uniform int uIsDark;',
    'uniform int uWorldMode;',
    'uniform int uHasShadow;',
    'uniform vec4 uShadow;',
    'out vec4 fragColor;',
    'void main() {',
    '  float v = clamp(vNdc.y * 0.5 + 0.5, 0.0, 1.0);',
    '  float rad = length(vNdc * vec2(0.75, 0.95));',
    '  vec3 topCol = (uIsDark != 0) ? vec3(0.118, 0.133, 0.161) : vec3(0.898, 0.914, 0.937);',
    '  vec3 botCol = (uIsDark != 0) ? vec3(0.072, 0.082, 0.102) : vec3(0.816, 0.843, 0.882);',
    '  vec3 bg = mix(botCol, topCol, smoothstep(0.0, 1.0, v));',
    '  bg *= (uIsDark != 0) ? (1.0 - 0.16 * clamp(rad * rad, 0.0, 1.0)) : (1.0 - 0.05 * clamp(rad * rad, 0.0, 1.0));',
    '  vec4 pNear = uInvViewProj * vec4(vNdc, -1.0, 1.0);',
    '  vec4 pFar  = uInvViewProj * vec4(vNdc,  1.0, 1.0);',
    '  vec3 ro = pNear.xyz / max(abs(pNear.w), 1e-6) * sign(pNear.w + 1e-9);',
    '  vec3 rf = pFar.xyz  / max(abs(pFar.w),  1e-6) * sign(pFar.w  + 1e-9);',
    '  vec3 rd = normalize(rf - ro);',
    '  float depthOut = 0.999999;',
    '  vec3 col = bg;',
    '  if ((uShowGrid != 0 || uHasShadow != 0) && abs(rd.z) > 1e-4) {',
    '    float t = -ro.z / rd.z;',
    '    if (t > 0.0) {',
    '      vec2 hit = ro.xy + rd.xy * t;',
    '      vec4 clip = uViewProj * vec4(hit, 0.0, 1.0);',
    '      if (clip.w > 0.0) {',
    '        float ndcZ = clip.z / clip.w;',
    '        if (ndcZ >= -1.0 && ndcZ <= 1.0) {',
    '          depthOut = clamp(ndcZ * 0.5 + 0.5, 0.00001, 0.999998);',
    '          vec2 fw = max(fwidth(hit), vec2(1e-3));',
    '          float maxR = (uWorldMode != 0) ? 7200.0 : 960.0;',
    '          float distFade = 1.0 - smoothstep(maxR * 0.25, maxR, length(hit - ro.xy));',
    '          float grazeFade = smoothstep(0.02, 0.22, abs(rd.z));',
    '          float fade = distFade * grazeFade;',
    '          if (uHasShadow != 0) {',
    '            vec2 sd = (hit - uShadow.xy) / max(uShadow.zw, vec2(1.0));',
    '            float sr2 = dot(sd, sd);',
    '            float sh = exp(-sr2 * 2.1) * smoothstep(1.45, 0.2, sr2);',
    '            col *= (1.0 - sh * ((uIsDark != 0) ? 0.42 : 0.24));',
    '          }',
    '          if (uShowGrid != 0 && fade > 0.002) {',
    '            float minorStep = (uWorldMode != 0) ? 64.0 : 16.0;',
    '            float majorStep = (uWorldMode != 0) ? 256.0 : 64.0;',
    '            float superStep = (uWorldMode != 0) ? 1024.0 : 256.0;',
    '            vec2 g1 = abs(fract(hit / minorStep - 0.5) - 0.5) / (fw / minorStep);',
    '            vec2 g2 = abs(fract(hit / majorStep - 0.5) - 0.5) / (fw / majorStep);',
    '            vec2 g3 = abs(fract(hit / superStep - 0.5) - 0.5) / (fw / superStep);',
    '            float l1 = (1.0 - smoothstep(0.0, 1.15, min(g1.x, g1.y))) * 0.30;',
    '            float l2 = (1.0 - smoothstep(0.0, 1.25, min(g2.x, g2.y))) * 0.56;',
    '            float l3 = (1.0 - smoothstep(0.0, 1.35, min(g3.x, g3.y))) * 0.78;',
    '            vec3 gridCol = (uIsDark != 0) ? vec3(0.30, 0.35, 0.43) : vec3(0.53, 0.58, 0.66);',
    '            float gA = max(l1, max(l2, l3)) * fade;',
    '            col = mix(col, gridCol, clamp(gA, 0.0, 0.85));',
    '            float axX = 1.0 - smoothstep(0.0, 1.65, abs(hit.y) / fw.y);',
    '            float axY = 1.0 - smoothstep(0.0, 1.65, abs(hit.x) / fw.x);',
    '            if (axX > 0.001) {',
    '              vec3 xCol = (hit.x >= 0.0) ? vec3(0.90, 0.29, 0.31) : vec3(0.56, 0.24, 0.27);',
    '              col = mix(col, xCol, clamp(axX * fade * 0.92, 0.0, 1.0));',
    '            }',
    '            if (axY > 0.001) {',
    '              vec3 yCol = (hit.y >= 0.0) ? vec3(0.27, 0.78, 0.44) : vec3(0.22, 0.50, 0.32);',
    '              col = mix(col, yCol, clamp(axY * fade * 0.92, 0.0, 1.0));',
    '            }',
    '          }',
    '        }',
    '      }',
    '    }',
    '  }',
    '  gl_FragDepth = depthOut;',
    '  fragColor = vec4(col, 1.0);',
    '}'
  ].join('\n');

  var MESH_VS = [
    '#version 300 es',
    'precision highp float;',
    'layout(location = 0) in vec4 aPosMetal;',
    'layout(location = 1) in vec4 aNormZone;',
    'layout(location = 2) in vec4 aUvBary;',
    'layout(location = 3) in vec4 aAlbedoRough;',
    'layout(location = 4) in vec4 aEmissiveFlags;',
    'uniform mat4 uViewProj;',
    'out vec3 vWorldPos;',
    'out vec3 vNormal;',
    'out vec2 vUv;',
    'out vec3 vBary;',
    'out vec3 vAlbedo;',
    'out float vRough;',
    'out float vMetal;',
    'out float vZone;',
    'out vec3 vEmissive;',
    'out float vFlags;',
    'void main() {',
    '  vWorldPos = aPosMetal.xyz;',
    '  vMetal = aPosMetal.w;',
    '  vNormal = aNormZone.xyz;',
    '  vZone = aNormZone.w;',
    '  vUv = aUvBary.xy;',
    '  vBary = vec3(aUvBary.x * 0.0 + aUvBary.z, aUvBary.w, max(0.0, 1.0 - aUvBary.z - aUvBary.w));',
    '  vAlbedo = aAlbedoRough.rgb;',
    '  vRough = aAlbedoRough.a;',
    '  vEmissive = aEmissiveFlags.rgb;',
    '  vFlags = aEmissiveFlags.w;',
    '  gl_Position = uViewProj * vec4(aPosMetal.xyz, 1.0);',
    '}'
  ].join('\n');

  var MESH_FS = [
    '#version 300 es',
    'precision highp float;',
    'in vec3 vWorldPos;',
    'in vec3 vNormal;',
    'in vec2 vUv;',
    'in vec3 vBary;',
    'in vec3 vAlbedo;',
    'in float vRough;',
    'in float vMetal;',
    'in float vZone;',
    'in vec3 vEmissive;',
    'in float vFlags;',
    'uniform vec3 uEye;',
    'uniform int uMode;',
    'uniform float uSplitX;',
    'uniform int uHasAlbedoTex;',
    'uniform int uHasEmissiveTex;',
    'uniform sampler2D uAlbedoTex;',
    'uniform sampler2D uEmissiveTex;',
    'uniform int uAlphaMode;',
    'uniform float uAlphaCutoff;',
    'uniform float uEmissiveGain;',
    'uniform int uShowWire;',
    'uniform int uShowSteep;',
    'uniform int uIsDark;',
    'out vec4 fragColor;',
    'vec3 srgbToLinear(vec3 c) { return pow(max(c, vec3(0.0)), vec3(2.2)); }',
    'vec3 linearToSrgb(vec3 c) { return pow(clamp(c, 0.0, 1.0), vec3(1.0 / 2.2)); }',
    'vec3 acesFilm(vec3 x) {',
    '  return clamp((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0, 1.0);',
    '}',
    'void main() {',
    '  int flags = int(vFlags + 0.5);',
    '  vec4 texC = vec4(1.0);',
    '  if (uHasAlbedoTex != 0) {',
    '    texC = texture(uAlbedoTex, vUv);',
    '    texC.rgb = srgbToLinear(texC.rgb);',
    '  }',
    '  if (uAlphaMode == 1 && texC.a < uAlphaCutoff) discard;',
    '  vec3 baseCol = vAlbedo * texC.rgb;',
    '  vec3 emiCol = vEmissive;',
    '  if (uHasEmissiveTex != 0) {',
    '    emiCol *= srgbToLinear(texture(uEmissiveTex, vUv).rgb);',
    '  }',
    '  vec3 N = normalize(length(vNormal) > 1e-4 ? vNormal : vec3(0.0, 0.0, 1.0));',
    '  if (!gl_FrontFacing && uMode != 1) N = -N;',
    '  vec3 V = normalize(uEye - vWorldPos);',
    '  int mode = (uSplitX > 0.0 && gl_FragCoord.x < uSplitX) ? 0 : uMode;',
    '  if ((flags & 4) != 0 && (mode == 0 || mode == 6)) {',
    '    vec3 fw3 = max(fwidth(vWorldPos), vec3(1e-3));',
    '    vec3 g64 = abs(fract(vWorldPos / 64.0 - 0.5) - 0.5) / (fw3 / 64.0);',
    '    float gln = 1.0 - smoothstep(0.0, 1.35, min(g64.x, min(g64.y, g64.z)));',
    '    baseCol *= (1.0 - gln * 0.18);',
    '  }',
    '  if ((flags & 2) != 0 && uShowSteep != 0 && (mode == 0 || mode == 4)) {',
    '    float stripe = step(0.5, fract((vWorldPos.x + vWorldPos.y) * 0.03125));',
    '    baseCol = mix(baseCol, vec3(0.88, 0.16, 0.08), 0.35 + 0.30 * stripe);',
    '  }',
    '  vec3 outSrgb = vec3(0.5);',
    '  float outAlpha = (uAlphaMode == 2) ? clamp(texC.a * 0.65, 0.18, 0.88) : 1.0;',
    '  if (mode == 0) {',
    '    float rough = clamp(vRough, 0.05, 1.0);',
    '    float metal = clamp(vMetal, 0.0, 1.0);',
    '    vec3 L1 = normalize(vec3(0.56, -0.52, 0.65));',
    '    vec3 L2 = normalize(vec3(-0.66, -0.28, 0.44));',
    '    vec3 L3 = normalize(vec3(-0.18, 0.84, 0.51));',
    '    float ndl1 = max(dot(N, L1), 0.0);',
    '    float ndl2 = max(dot(N, L2), 0.0);',
    '    float ndl3 = max(dot(N, L3), 0.0);',
    '    vec3 H1 = normalize(L1 + V);',
    '    float ndh = max(dot(N, H1), 0.0);',
    '    float a2 = rough * rough * rough * rough;',
    '    float denom = ndh * ndh * (a2 - 1.0) + 1.0;',
    '    float D = a2 / max(3.14159 * denom * denom, 1e-4);',
    '    vec3 F0 = mix(vec3(0.04), baseCol, metal);',
    '    float ndv = max(dot(N, V), 0.02);',
    '    vec3 F = F0 + (1.0 - F0) * pow(1.0 - ndv, 5.0);',
    '    vec3 spec = D * F * (0.35 / max(rough, 0.12)) * ndl1;',
    '    vec3 kd = (1.0 - F) * (1.0 - metal);',
    '    vec3 skyAmb = (uIsDark != 0) ? vec3(0.20, 0.23, 0.29) : vec3(0.32, 0.35, 0.40);',
    '    vec3 gndAmb = (uIsDark != 0) ? vec3(0.08, 0.08, 0.10) : vec3(0.16, 0.17, 0.19);',
    '    vec3 hemi = mix(gndAmb, skyAmb, N.z * 0.5 + 0.5);',
    '    vec3 hdr = kd * baseCol * (hemi + vec3(2.35, 2.28, 2.16) * ndl1 + vec3(0.68, 0.78, 0.96) * ndl2 + vec3(0.55, 0.62, 0.74) * ndl3);',
    '    hdr += spec * vec3(2.2, 2.15, 2.05) + F * pow(1.0 - ndv, 3.0) * 0.22;',
    '    hdr += emiCol * uEmissiveGain;',
    '    outSrgb = linearToSrgb(acesFilm(hdr));',
    '  } else if (mode == 1) {',
    '    float shade = 0.35 + 0.65 * abs(dot(N, V));',
    '    if (!gl_FrontFacing) {',
    '      outSrgb = vec3(0.95, 0.22, 0.56) * shade;',
    '    } else if (uAlphaMode == 1 || (flags & 64) != 0) {',
    '      outSrgb = vec3(0.20, 0.86, 0.52) * shade;',
    '    } else if (uAlphaMode == 2) {',
    '      outSrgb = vec3(0.26, 0.72, 0.96) * shade;',
    '    } else {',
    '      outSrgb = vec3(0.46, 0.51, 0.59) * shade;',
    '    }',
    '    outAlpha = 1.0;',
    '  } else if (mode == 2) {',
    '    float sil = 0.04 + 0.16 * pow(1.0 - clamp(abs(dot(N, V)), 0.0, 1.0), 1.6);',
    '    vec3 hdrE = baseCol * sil + emiCol * max(uEmissiveGain, 1.0);',
    '    outSrgb = linearToSrgb(acesFilm(hdrE));',
    '    outAlpha = 1.0;',
    '  } else if (mode == 3) {',
    '    float shade = 0.38 + 0.62 * max(dot(N, normalize(vec3(0.45, -0.5, 0.72))), 0.15);',
    '    vec3 cCol = ((flags & 16) != 0) ? vec3(0.18, 0.84, 0.90) : vec3(0.88, 0.62, 0.22);',
    '    vec3 bw = fwidth(vBary);',
    '    float edge = 1.0 - smoothstep(0.0, 1.25, min(vBary.x / max(bw.x, 1e-4), min(vBary.y / max(bw.y, 1e-4), vBary.z / max(bw.z, 1e-4))));',
    '    outSrgb = mix(cCol * shade, cCol * 1.15, edge * 0.45);',
    '    outAlpha = ((flags & 16) != 0) ? 0.72 : 1.0;',
    '  } else if (mode == 4) {',
    '    float shade = 0.40 + 0.60 * max(dot(N, normalize(vec3(0.4, -0.45, 0.78))), 0.15);',
    '    if ((flags & 32) != 0) {',
    '      vec3 bw = fwidth(vBary);',
    '      float edge = 1.0 - smoothstep(0.0, 1.4, min(vBary.x / max(bw.x, 1e-4), min(vBary.y / max(bw.y, 1e-4), vBary.z / max(bw.z, 1e-4))));',
    '      outSrgb = mix(vec3(0.14, 0.78, 0.50) * shade, vec3(0.42, 0.98, 0.74), edge * 0.65);',
    '    } else {',
    '      outSrgb = vec3(0.24, 0.27, 0.33) * shade;',
    '    }',
    '    outAlpha = 1.0;',
    '  } else if (mode == 5) {',
    '    vec2 uvS = vUv * 12.0;',
    '    vec2 fw = fwidth(uvS);',
    '    vec2 p = fract(uvS) - 0.5;',
    '    vec2 s = clamp((abs(p) - 0.25) / max(fw, vec2(1e-3)) + 0.5, 0.0, 1.0);',
    '    float chk = abs(step(0.5, fract(uvS.x)) - step(0.5, fract(uvS.y)));',
    '    float filt = mix(chk, 0.5, clamp(max(fw.x, fw.y) * 1.4, 0.0, 1.0));',
    '    vec3 tint = vec3(0.35 + 0.45 * fract(vUv.x), 0.35 + 0.45 * fract(vUv.y), 0.72);',
    '    float shade = 0.45 + 0.55 * max(dot(N, normalize(vec3(0.5, -0.5, 0.7))), 0.1);',
    '    outSrgb = mix(tint * 0.42, tint * 1.05, filt) * shade;',
    '    outAlpha = 1.0;',
    '  } else if (mode == 6) {',
    '    outSrgb = linearToSrgb(baseCol);',
    '    outAlpha = 1.0;',
    '  } else if (mode == 7) {',
    '    outSrgb = normalize(N) * 0.5 + 0.5;',
    '    outAlpha = 1.0;',
    '  } else if (mode == 8) {',
    '    outSrgb = vec3(clamp(vRough, 0.0, 1.0));',
    '    outAlpha = 1.0;',
    '  } else {',
    '    int z = int(vZone + 0.5);',
    '    vec3 zc = vec3(0.54, 0.59, 0.67);',
    '    if (z == 1) zc = vec3(0.93, 0.27, 0.30);',
    '    else if (z == 2) zc = vec3(0.26, 0.59, 0.95);',
    '    else if (z == 3) zc = vec3(0.94, 0.68, 0.21);',
    '    else if (z == 4) zc = vec3(0.24, 0.80, 0.49);',
    '    else if (z == 5) zc = vec3(0.73, 0.40, 0.95);',
    '    float shade = 0.38 + 0.62 * max(dot(N, normalize(vec3(0.52, -0.48, 0.70))), 0.12);',
    '    outSrgb = zc * shade;',
    '    outAlpha = 1.0;',
    '  }',
    '  if (uShowWire != 0) {',
    '    vec3 bw = max(fwidth(vBary), vec3(1e-4));',
    '    vec3 eb = vBary / bw;',
    '    float wEdge = 1.0 - smoothstep(0.0, 1.35, min(eb.x, min(eb.y, eb.z)));',
    '    vec3 wCol = (uIsDark != 0) ? vec3(0.86, 0.91, 0.98) : vec3(0.12, 0.16, 0.22);',
    '    outSrgb = mix(outSrgb, wCol, wEdge * 0.78);',
    '  }',
    '  fragColor = vec4(outSrgb, outAlpha);',
    '}'
  ].join('\n');

  var COLOR_VS = [
    '#version 300 es',
    'precision highp float;',
    'layout(location = 0) in vec3 aPos;',
    'layout(location = 1) in vec4 aColor;',
    'uniform mat4 uViewProj;',
    'out vec4 vColor;',
    'void main() {',
    '  vColor = aColor;',
    '  gl_Position = uViewProj * vec4(aPos, 1.0);',
    '}'
  ].join('\n');

  var COLOR_FS = [
    '#version 300 es',
    'precision highp float;',
    'in vec4 vColor;',
    'out vec4 fragColor;',
    'void main() {',
    '  fragColor = vColor;',
    '}'
  ].join('\n');

  var POINT_VS = [
    '#version 300 es',
    'precision highp float;',
    'layout(location = 0) in vec4 aPosSize;',
    'layout(location = 1) in vec4 aColor;',
    'uniform mat4 uViewProj;',
    'uniform float uViewportH;',
    'uniform float uProjScale;',
    'out vec4 vColor;',
    'void main() {',
    '  vColor = aColor;',
    '  vec4 clip = uViewProj * vec4(aPosSize.xyz, 1.0);',
    '  gl_Position = clip;',
    '  float w = max(clip.w, 1.0);',
    '  gl_PointSize = clamp((aPosSize.w * uProjScale * uViewportH * 0.5) / w, 3.0, 42.0);',
    '}'
  ].join('\n');

  var POINT_FS = [
    '#version 300 es',
    'precision highp float;',
    'in vec4 vColor;',
    'out vec4 fragColor;',
    'void main() {',
    '  vec2 d = gl_PointCoord * 2.0 - 1.0;',
    '  float r2 = dot(d, d);',
    '  if (r2 > 1.0) discard;',
    '  float falloff = exp(-r2 * 2.4) * (1.0 - r2 * 0.65);',
    '  fragColor = vec4(vColor.rgb, vColor.a * falloff);',
    '}'
  ].join('\n');

  function compileShader(gl, type, src) {
    var sh = gl.createShader(type);
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
      gl.deleteShader(sh);
      return null;
    }
    return sh;
  }

  function linkProgram(gl, vsSrc, fsSrc) {
    var vs = compileShader(gl, gl.VERTEX_SHADER, vsSrc);
    var fs = compileShader(gl, gl.FRAGMENT_SHADER, fsSrc);
    if (!vs || !fs) return null;
    var prog = gl.createProgram();
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    gl.deleteShader(vs);
    gl.deleteShader(fs);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      gl.deleteProgram(prog);
      return null;
    }
    return prog;
  }

  function create(opts) {
    var canvas = opts.canvas;
    var gl = null;
    var ctx2d = null;
    var glRenderer = '';
    var isSoftwareGl = false;
    if (canvas) {
      try {
        gl = canvas.getContext('webgl2', {
          alpha: false,
          antialias: true,
          depth: true,
          preserveDrawingBuffer: true
        });
      } catch (e) {
        gl = null;
      }
      if (gl) {
        try {
          var dbgInfo = gl.getExtension('WEBGL_debug_renderer_info');
          glRenderer = String((dbgInfo ? gl.getParameter(dbgInfo.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER)) || '');
          isSoftwareGl = /swiftshader|basic render|warp|llvmpipe|software/i.test(glRenderer);
        } catch (e) {
          glRenderer = '';
          isSoftwareGl = false;
        }
      }
      if (!gl) {
        ctx2d = canvas.getContext('2d', { willReadFrequently: true });
      }
    }

    var gpu = null;
    if (gl) {
      var pStage = linkProgram(gl, STAGE_VS, STAGE_FS);
      var pMesh = linkProgram(gl, MESH_VS, MESH_FS);
      var pColor = linkProgram(gl, COLOR_VS, COLOR_FS);
      var pPoint = linkProgram(gl, POINT_VS, POINT_FS);
      if (pStage && pMesh && pColor && pPoint) {
        var emptyVao = gl.createVertexArray();
        var dynVao = gl.createVertexArray();
        var dynVbo = gl.createBuffer();
        gl.bindVertexArray(dynVao);
        gl.bindBuffer(gl.ARRAY_BUFFER, dynVbo);
        gl.enableVertexAttribArray(0);
        gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 28, 0);
        gl.enableVertexAttribArray(1);
        gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 28, 12);
        gl.bindVertexArray(null);

        var whiteTex = gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D, whiteTex);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([255, 255, 255, 255]));
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);

        gpu = {
          progStage: pStage,
          progMesh: pMesh,
          progColor: pColor,
          progPoint: pPoint,
          emptyVao: emptyVao,
          dynVao: dynVao,
          dynVbo: dynVbo,
          whiteTex: whiteTex,
          uStage: {
            uViewProj: gl.getUniformLocation(pStage, 'uViewProj'),
            uInvViewProj: gl.getUniformLocation(pStage, 'uInvViewProj'),
            uShowGrid: gl.getUniformLocation(pStage, 'uShowGrid'),
            uIsDark: gl.getUniformLocation(pStage, 'uIsDark'),
            uWorldMode: gl.getUniformLocation(pStage, 'uWorldMode'),
            uHasShadow: gl.getUniformLocation(pStage, 'uHasShadow'),
            uShadow: gl.getUniformLocation(pStage, 'uShadow')
          },
          uMesh: {
            uViewProj: gl.getUniformLocation(pMesh, 'uViewProj'),
            uEye: gl.getUniformLocation(pMesh, 'uEye'),
            uMode: gl.getUniformLocation(pMesh, 'uMode'),
            uSplitX: gl.getUniformLocation(pMesh, 'uSplitX'),
            uHasAlbedoTex: gl.getUniformLocation(pMesh, 'uHasAlbedoTex'),
            uHasEmissiveTex: gl.getUniformLocation(pMesh, 'uHasEmissiveTex'),
            uAlbedoTex: gl.getUniformLocation(pMesh, 'uAlbedoTex'),
            uEmissiveTex: gl.getUniformLocation(pMesh, 'uEmissiveTex'),
            uAlphaMode: gl.getUniformLocation(pMesh, 'uAlphaMode'),
            uAlphaCutoff: gl.getUniformLocation(pMesh, 'uAlphaCutoff'),
            uEmissiveGain: gl.getUniformLocation(pMesh, 'uEmissiveGain'),
            uShowWire: gl.getUniformLocation(pMesh, 'uShowWire'),
            uShowSteep: gl.getUniformLocation(pMesh, 'uShowSteep'),
            uIsDark: gl.getUniformLocation(pMesh, 'uIsDark')
          },
          uColor: {
            uViewProj: gl.getUniformLocation(pColor, 'uViewProj')
          },
          uPoint: {
            uViewProj: gl.getUniformLocation(pPoint, 'uViewProj'),
            uViewportH: gl.getUniformLocation(pPoint, 'uViewportH'),
            uProjScale: gl.getUniformLocation(pPoint, 'uProjScale')
          },
          textures: [],
          batches: [],
          transTris: null,
          depthLines: null,
          xrayLines: null,
          points: null
        };
      } else {
        gl = null;
      }
    }

    var st = {
      backend: gpu ? 'webgl2' : '2d',
      yawDeg: -41.0,
      pitchDeg: 20.0,
      dist: 148.0,
      target: [0.0, 0.0, 32.0],
      fov: 50.0,
      camView: 'perspective',
      walkEye: [-180.0, -110.0, DOOM_EYE_HEIGHT],
      walkFloorZ: 0.0,
      walkKeys: { w: false, a: false, s: false, d: false, shift: false },
      walkRafId: 0,
      walkStepInFlight: false,
      debugMode: 0,
      timeS: 0.0,
      turntable: false,
      overlays: { grid: true, bounds: false, wire: false, sockets: false },
      targetAsset: '',
      splitPreview: false,
      /* Scene & render lifecycle */
      sceneLoaded: false,
      sceneDirty: true,
      sceneAutoFrame: true,
      sceneInFlight: false,
      sceneQueued: false,
      sceneSeq: 0,
      drawRafId: 0,
      inFlight: false,
      queued: false,
      framesRendered: 0,
      lastFrameMs: 0.0,
      rgbaFetchCount: 0,
      sceneFetchCount: 0,
      lastSource: 'empty',
      statusLabel: 'Empty stage',
      hasSubject: false,
      emissiveGain: 1.0,
      showSteep: true,
      boundsMin: [0.0, 0.0, 0.0],
      boundsMax: [0.0, 0.0, 0.0],
      shadow: [0.0, 0.0, 0.0, 0.0],
      worldExtrude: null,
      sculptCursorPos: null,
      lastTris: 0,
      lastSurfaces: 0,
      lastNonBlank: false,
      lastChecksum: 0,
      /* Pointer & gizmo state */
      dragging: false,
      dragPan: false,
      lastX: 0,
      lastY: 0,
      pointerDown: false,
      pointerId: -1,
      downX: 0,
      downY: 0,
      latestX: 0,
      latestY: 0,
      pickPending: false,
      pickSeq: 0,
      gizmoDragging: false,
      dragInFlight: false,
      queuedDragXY: null,
      hoverInFlight: false,
      queuedHoverXY: null,
      activeGizmo: null,
      activeHandle: 'none',
      gizmos: [],
      /* Phase 7 3D World, Terrain Sculpt & Composer Overlay state */
      worldActive: false,
      worldFramed: false,
      worldRoomName: 'arena_main',
      worldNavHull: 'monster48',
      worldTool: 'select',
      worldGridSnap: 16.0,
      worldSelectedId: '',
      worldHoverFace: 'none',
      worldLabel: '',
      worldPickPending: false,
      worldFaceDragging: false,
      worldDragItemId: '',
      worldDragFace: 'none',
      worldDragDelta: 0.0,
      worldDragMoved: false,
      worldClickCandidateId: '',
      terrainSculpting: false,
      terrainPickPending: false,
      terrainInFlight: false,
      queuedTerrainXY: null,
      sculptOpts: {
        op: 'raise',
        terrainId: 't1',
        radius: 256.0,
        strength: 18.0,
        targetZ: 0.0,
        paintLayer: 0,
        seed: 1337
      },
      sculptStartXY: [0.0, 0.0],
      sculptLastXY: [0.0, 0.0],
      scaleRefs: {
        slayer: true,
        jumpRings: true,
        monster48: false,
        monster96: false,
        monster128: false,
        doorways: true,
        navmesh: true,
        steepSlopes: true
      },
      composerDomain: '',
      previewFrame: 0,
      previewTotalFrames: 0,
      frameRpcInFlight: false,
      queuedPreviewFrame: null,
      frameWaiters: [],
      rafId: 0,
      waiters: []
    };

    function byId(id) { return document.getElementById(id); }

    function gizmosVisible() {
      return !st.worldActive && !!(st.overlays.sockets || st.overlays.bounds || st.debugMode === 9);
    }

    function overlayMask() {
      var m = 0;
      if (st.overlays.grid) m |= 1;
      if (st.overlays.bounds) m |= 2;
      if (st.overlays.wire) m |= 4;
      if (st.overlays.sockets) m |= 8;
      return m;
    }

    function ensureFooterSlot(id) {
      var el = byId(id);
      if (el) return el;
      var footer = byId('viewportFooter');
      if (!footer) return null;
      el = document.createElement('span');
      el.id = id;
      var spacer = footer.querySelector('.df-vp-footer-spacer');
      if (spacer) footer.insertBefore(el, spacer);
      else footer.appendChild(el);
      return el;
    }

    function computeEyeAndTarget() {
      var yaw = st.yawDeg * (Math.PI / 180.0);
      var pitch = st.pitchDeg * (Math.PI / 180.0);
      var cp = Math.cos(pitch);
      if (st.camView === 'walk') {
        var ex = st.walkEye[0], ey = st.walkEye[1], ez = st.walkEye[2];
        return {
          eye: [ex, ey, ez],
          target: [
            ex + cp * Math.cos(yaw) * 160.0,
            ey + cp * Math.sin(yaw) * 160.0,
            ez + Math.sin(pitch) * 160.0
          ]
        };
      }
      return {
        eye: [
          st.target[0] + st.dist * cp * Math.cos(yaw),
          st.target[1] + st.dist * cp * Math.sin(yaw),
          st.target[2] + st.dist * Math.sin(pitch)
        ],
        target: [st.target[0], st.target[1], st.target[2]]
      };
    }

    function syncCanvasSize() {
      if (!canvas) return { w: 640, h: 400 };
      var rect = canvas.getBoundingClientRect();
      var w = Math.max(160, Math.min(1920, Math.round(rect.width || canvas.width || 640)));
      var h = Math.max(120, Math.min(1200, Math.round(rect.height || canvas.height || 400)));
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      return { w: w, h: h };
    }

    function canvasLocalXY(clientX, clientY) {
      var dims = syncCanvasSize();
      if (!canvas) return { x: 0, y: 0, w: dims.w, h: dims.h };
      var rect = canvas.getBoundingClientRect();
      var rw = rect.width > 1 ? rect.width : dims.w;
      var rh = rect.height > 1 ? rect.height : dims.h;
      return {
        x: (clientX - rect.left) * (dims.w / rw),
        y: (clientY - rect.top) * (dims.h / rh),
        w: dims.w,
        h: dims.h
      };
    }

    function cameraPayload() {
      var ct = computeEyeAndTarget();
      return {
        eye: ct.eye,
        target: ct.target,
        fov: st.fov
      };
    }

    function fmtInt(n) {
      return String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    }

    function updateFooter() {
      var passEl = byId('vpStatPass');
      if (passEl) passEl.textContent = PASS_NAMES[st.debugMode] || 'Lit PBR';
      var srcEl = byId('vpStatSource');
      if (srcEl) {
        srcEl.textContent = st.statusLabel || (st.lastSource === 'world_stage' ? '3D World Stage' : 'Empty stage');
      }
      var gizmoEl = ensureFooterSlot('vpStatGizmo');
      if (gizmoEl) {
        if (st.worldActive) {
          gizmoEl.textContent = st.worldLabel || '';
        } else {
          gizmoEl.textContent = (gizmosVisible() && st.activeGizmo && st.activeGizmo.label)
            ? st.activeGizmo.label
            : '';
        }
      }
      var frameEl = ensureFooterSlot('vpStatFrame');
      if (frameEl) {
        frameEl.textContent = st.previewTotalFrames > 0
          ? ('Frame ' + st.previewFrame + ' / ' + st.previewTotalFrames)
          : '';
      }
      var trisEl = byId('vpStatTris');
      if (trisEl) {
        trisEl.textContent = st.lastTris > 0 ? ('Tris ' + fmtInt(st.lastTris)) : '0 tris';
      }
      var surfEl = byId('vpStatSurfaces');
      if (surfEl) surfEl.textContent = st.lastSurfaces > 0 ? ('Surfaces ' + st.lastSurfaces) : '';
      var camEl = byId('viewportCamReadout');
      if (camEl) {
        var preset = CAMERA_PRESETS[st.camView] || CAMERA_PRESETS.perspective;
        if (st.camView === 'walk') {
          camEl.textContent = 'Walk (83u Eye)  Z ' + Math.round(st.walkEye[2]) + 'u';
        } else {
          camEl.textContent = preset.label + '  ' + Math.round(st.fov) + ' deg  Dist ' + Math.round(st.dist);
        }
      }
    }

    function flushWaiters() {
      if (!st.waiters.length) return;
      var list = st.waiters.slice();
      st.waiters.length = 0;
      for (var i = 0; i < list.length; i++) {
        try { list[i](getStats()); } catch (e) {}
      }
    }

    /* -----------------------------------------------------------------------
     * GPU Resource Cleanup & DFVS v1 Binary Scene Upload
     * ----------------------------------------------------------------------- */
    function freeGpuScene() {
      if (!gl || !gpu) return;
      for (var i = 0; i < gpu.textures.length; i++) {
        if (gpu.textures[i]) gl.deleteTexture(gpu.textures[i]);
      }
      gpu.textures.length = 0;
      for (var b = 0; b < gpu.batches.length; b++) {
        if (gpu.batches[b].vao) gl.deleteVertexArray(gpu.batches[b].vao);
        if (gpu.batches[b].vbo) gl.deleteBuffer(gpu.batches[b].vbo);
      }
      gpu.batches.length = 0;
      var extras = ['transTris', 'depthLines', 'xrayLines', 'points'];
      for (var k = 0; k < extras.length; k++) {
        var obj = gpu[extras[k]];
        if (obj) {
          if (obj.vao) gl.deleteVertexArray(obj.vao);
          if (obj.vbo) gl.deleteBuffer(obj.vbo);
          gpu[extras[k]] = null;
        }
      }
    }

    function createColorStreamBuffer(f32, vertCount) {
      if (!gl || !f32 || vertCount <= 0) return null;
      var vao = gl.createVertexArray();
      var vbo = gl.createBuffer();
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
      gl.bufferData(gl.ARRAY_BUFFER, f32, gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 28, 0);
      gl.enableVertexAttribArray(1);
      gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 28, 12);
      gl.bindVertexArray(null);
      return { vao: vao, vbo: vbo, count: vertCount };
    }

    function createPointStreamBuffer(f32, vertCount) {
      if (!gl || !f32 || vertCount <= 0) return null;
      var vao = gl.createVertexArray();
      var vbo = gl.createBuffer();
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
      gl.bufferData(gl.ARRAY_BUFFER, f32, gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 4, gl.FLOAT, false, 32, 0);
      gl.enableVertexAttribArray(1);
      gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 32, 16);
      gl.bindVertexArray(null);
      return { vao: vao, vbo: vbo, count: vertCount };
    }

    function isPowerOfTwo(v) {
      return v > 0 && (v & (v - 1)) === 0;
    }

    function parseAndUploadDfvs(buf) {
      if (!gl || !gpu || !buf || buf.byteLength < 16) return false;
      var dv = new DataView(buf);
      if (dv.getUint32(0, true) !== DFVS_MAGIC || dv.getUint32(4, true) !== 1) {
        return false;
      }
      var jsonLen = dv.getUint32(8, true);
      var binOffset = dv.getUint32(12, true);
      if (16 + jsonLen > buf.byteLength || binOffset > buf.byteLength) return false;

      var jsonBytes = new Uint8Array(buf, 16, jsonLen);
      var jsonStr = new TextDecoder('utf-8').decode(jsonBytes);
      var meta = JSON.parse(jsonStr);

      freeGpuScene();

      /* Upload RGBA8 textures */
      var texList = Array.isArray(meta.textures) ? meta.textures : [];
      for (var ti = 0; ti < texList.length; ti++) {
        var td = texList[ti];
        var tw = td.w | 0, th = td.h | 0;
        var off = binOffset + (td.byteOffset | 0);
        var len = td.byteLength | 0;
        if (tw <= 0 || th <= 0 || off + len > buf.byteLength || len < tw * th * 4) {
          gpu.textures.push(null);
          continue;
        }
        var pixels = new Uint8Array(buf, off, tw * th * 4);
        var tex = gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D, tex);
        gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, tw, th, 0, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.REPEAT);
        if (isPowerOfTwo(tw) && isPowerOfTwo(th)) {
          gl.generateMipmap(gl.TEXTURE_2D);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
        } else {
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
        }
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
        gpu.textures.push(tex);
      }

      /* Upload 3D surface triangle batches (80 bytes / 20 floats per vertex) */
      var batchList = Array.isArray(meta.batches) ? meta.batches : [];
      for (var bi = 0; bi < batchList.length; bi++) {
        var bd = batchList[bi];
        var vc = bd.vertCount | 0;
        var boff = binOffset + (bd.byteOffset | 0);
        var blen = bd.byteLength | 0;
        if (vc <= 0 || boff + blen > buf.byteLength || blen < vc * 80) continue;
        var f32 = new Float32Array(buf, boff, vc * 20);
        var vao = gl.createVertexArray();
        var vbo = gl.createBuffer();
        gl.bindVertexArray(vao);
        gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
        gl.bufferData(gl.ARRAY_BUFFER, f32, gl.STATIC_DRAW);
        for (var loc = 0; loc < 5; loc++) {
          gl.enableVertexAttribArray(loc);
          gl.vertexAttribPointer(loc, 4, gl.FLOAT, false, 80, loc * 16);
        }
        gl.bindVertexArray(null);
        gpu.batches.push({
          vao: vao,
          vbo: vbo,
          vertCount: vc,
          passRole: bd.passRole | 0,
          albedoTex: (typeof bd.albedoTex === 'number') ? (bd.albedoTex | 0) : -1,
          emissiveTex: (typeof bd.emissiveTex === 'number') ? (bd.emissiveTex | 0) : -1,
          alphaMode: bd.alphaMode | 0,
          alphaCutoff: (typeof bd.alphaCutoff === 'number') ? bd.alphaCutoff : 0.5,
          twosided: !!bd.twosided
        });
      }

      function sliceColorStream(desc) {
        if (!desc || !desc.vertCount) return null;
        var vc2 = desc.vertCount | 0;
        var o2 = binOffset + (desc.byteOffset | 0);
        if (vc2 <= 0 || o2 + vc2 * 28 > buf.byteLength) return null;
        return createColorStreamBuffer(new Float32Array(buf, o2, vc2 * 7), vc2);
      }

      gpu.transTris = sliceColorStream(meta.translucentTris);
      gpu.depthLines = sliceColorStream(meta.depthLines);
      gpu.xrayLines = sliceColorStream(meta.xrayLines);

      if (meta.points && meta.points.vertCount > 0) {
        var pvc = meta.points.vertCount | 0;
        var poff = binOffset + (meta.points.byteOffset | 0);
        if (poff + pvc * 32 <= buf.byteLength) {
          gpu.points = createPointStreamBuffer(new Float32Array(buf, poff, pvc * 8), pvc);
        }
      }

      st.lastSource = String(meta.source || 'empty');
      st.statusLabel = String(meta.statusLabel || 'Empty stage');
      st.hasSubject = !!meta.hasSubject;
      st.lastTris = meta.tris | 0;
      st.lastSurfaces = meta.surfaces | 0;
      st.emissiveGain = (typeof meta.emissiveGain === 'number' && meta.emissiveGain > 0) ? meta.emissiveGain : 1.0;
      st.showSteep = meta.showSteep !== false;
      st.boundsMin = Array.isArray(meta.boundsMin) ? meta.boundsMin.slice(0, 3) : [0, 0, 0];
      st.boundsMax = Array.isArray(meta.boundsMax) ? meta.boundsMax.slice(0, 3) : [0, 0, 0];
      st.shadow = Array.isArray(meta.shadow) ? meta.shadow.slice(0, 4) : [0, 0, 0, 0];
      st.worldExtrude = meta.worldExtrude || null;

      if (Array.isArray(meta.gizmos)) {
        st.gizmos = meta.gizmos;
        var selIdx = (typeof meta.selectedGizmo === 'number') ? meta.selectedGizmo : -1;
        if (selIdx >= 0 && selIdx < st.gizmos.length) {
          st.activeGizmo = st.gizmos[selIdx];
        } else if (!st.gizmoDragging) {
          st.activeGizmo = null;
        }
      }

      /* Auto-frame newly selected non-world 3D assets cleanly */
      if (st.sceneAutoFrame && !st.worldActive && st.camView === 'perspective') {
        st.sceneAutoFrame = false;
        if (st.hasSubject) {
          var cx = 0.5 * (st.boundsMin[0] + st.boundsMax[0]);
          var cy = 0.5 * (st.boundsMin[1] + st.boundsMax[1]);
          var cz = 0.5 * (st.boundsMin[2] + st.boundsMax[2]);
          var sx = Math.max(1.0, st.boundsMax[0] - st.boundsMin[0]);
          var sy = Math.max(1.0, st.boundsMax[1] - st.boundsMin[1]);
          var sz = Math.max(1.0, st.boundsMax[2] - st.boundsMin[2]);
          var rad = 0.5 * Math.hypot(sx, sy, sz);
          st.target = [cx, cy, cz];
          st.dist = Math.max(42.0, Math.min(1200.0, rad * 2.35));
        } else {
          st.target = [0.0, 0.0, 26.0];
          st.dist = 148.0;
        }
      }

      st.sceneLoaded = true;
      st.sceneDirty = false;
      return true;
    }

    /* -----------------------------------------------------------------------
     * Dynamic Overlay Line Builder (Z-axis, Bounds, Sockets, Wounds, 6-Face Extrude, Sculpt Ring)
     * ----------------------------------------------------------------------- */
    function pushLine(arr, ax, ay, az, bx, by, bz, r, g, b, a) {
      arr.push(ax, ay, az, r, g, b, a, bx, by, bz, r, g, b, a);
    }

    function pushAabbLines(arr, mn, mx, r, g, b, a) {
      var c = [
        [mn[0], mn[1], mn[2]], [mx[0], mn[1], mn[2]], [mx[0], mx[1], mn[2]], [mn[0], mx[1], mn[2]],
        [mn[0], mn[1], mx[2]], [mx[0], mn[1], mx[2]], [mx[0], mx[1], mx[2]], [mn[0], mx[1], mx[2]]
      ];
      var edges = [
        [0, 1], [1, 2], [2, 3], [3, 0],
        [4, 5], [5, 6], [6, 7], [7, 4],
        [0, 4], [1, 5], [2, 6], [3, 7]
      ];
      for (var i = 0; i < 12; i++) {
        var p0 = c[edges[i][0]], p1 = c[edges[i][1]];
        pushLine(arr, p0[0], p0[1], p0[2], p1[0], p1[1], p1[2], r, g, b, a);
      }
    }

    function pushCircleLines(arr, cx, cy, cz, ax, ay, rad, r, g, b, a, segs) {
      var n = segs || 28;
      var px = cx + ax[0] * rad, py = cy + ax[1] * rad, pz = cz + ax[2] * rad;
      for (var i = 1; i <= n; i++) {
        var ang = (i / n) * Math.PI * 2.0;
        var ca = Math.cos(ang) * rad, sa = Math.sin(ang) * rad;
        var qx = cx + ax[0] * ca + ay[0] * sa;
        var qy = cy + ax[1] * ca + ay[1] * sa;
        var qz = cz + ax[2] * ca + ay[2] * sa;
        pushLine(arr, px, py, pz, qx, qy, qz, r, g, b, a);
        px = qx; py = qy; pz = qz;
      }
    }

    function buildDynamicDepthLines() {
      var lines = [];
      if (st.overlays.grid) {
        var zTop = st.worldActive ? 384.0 : 96.0;
        pushLine(lines, 0.0, 0.0, 0.0, 0.0, 0.0, zTop, 0.30, 0.58, 0.96, 0.90);
      }
      if (st.worldActive && st.worldTool === 'terrainSculpt' && Array.isArray(st.sculptCursorPos)) {
        var sp = st.sculptCursorPos;
        var sr = Math.max(8.0, st.sculptOpts.radius || 128.0);
        pushCircleLines(lines, sp[0], sp[1], sp[2] + 2.5, [1, 0, 0], [0, 1, 0], sr, 0.25, 0.88, 0.98, 0.95, 40);
        pushCircleLines(lines, sp[0], sp[1], sp[2] + 2.5, [1, 0, 0], [0, 1, 0], sr * 0.5, 0.25, 0.88, 0.98, 0.45, 28);
      }
      return lines;
    }

    function buildDynamicXrayLines(eye, vpH) {
      var lines = [];
      var fovScale = 2.0 * Math.tan((st.fov * Math.PI / 180.0) * 0.5) / Math.max(120.0, vpH);

      /* Bounds AABB overlay when Bounds is toggled on */
      if (!st.worldActive && st.overlays.bounds && st.hasSubject) {
        pushAabbLines(lines, st.boundsMin, st.boundsMax, 0.96, 0.78, 0.22, 0.92);
      }

      /* Interactive Spatial Gizmos (Sockets, Editor Bounds, Living Wound Spheres) */
      if (gizmosVisible() && Array.isArray(st.gizmos)) {
        for (var gi = 0; gi < st.gizmos.length; gi++) {
          var gz = st.gizmos[gi];
          if (!gz) continue;
          var isSel = !!(st.activeGizmo && st.activeGizmo.id === gz.id);
          if (st.activeGizmo && st.activeGizmo.id === gz.id) gz = st.activeGizmo;
          var kind = String(gz.kind || '');
          var pos = Array.isArray(gz.pos) ? gz.pos : [0, 0, 0];
          var dEye = Math.hypot(eye[0] - pos[0], eye[1] - pos[1], eye[2] - pos[2]);
          var hLen = Math.max(6.0, Math.min(84.0, dEye * fovScale * 54.0));

          var isBounds = (kind === 'bounds' || kind === 'editor_bounds');
          var isWound = (kind === 'wound' || kind === 'wound_sphere');
          var bmin = Array.isArray(gz.bmin) ? gz.bmin : (isBounds && Array.isArray(gz.pos) ? gz.pos : null);
          var bmax = Array.isArray(gz.bmax) ? gz.bmax : (isBounds && Array.isArray(gz.ext) ? gz.ext : null);
          if (isBounds && st.overlays.bounds && bmin && bmax) {
            pushAabbLines(lines, bmin, bmax, 1.0, isSel ? 0.90 : 0.76, 0.18, 0.96);
          } else if (isWound && (st.debugMode === 9 || st.overlays.sockets)) {
            var wr = Math.max(2.0, Number(gz.radius || 8.0));
            var wc = isSel ? [1.0, 0.36, 0.42] : [0.92, 0.26, 0.34];
            pushCircleLines(lines, pos[0], pos[1], pos[2], [1, 0, 0], [0, 1, 0], wr, wc[0], wc[1], wc[2], 0.92, 28);
            pushCircleLines(lines, pos[0], pos[1], pos[2], [1, 0, 0], [0, 0, 1], wr, wc[0], wc[1], wc[2], 0.78, 28);
            pushCircleLines(lines, pos[0], pos[1], pos[2], [0, 1, 0], [0, 0, 1], wr, wc[0], wc[1], wc[2], 0.78, 28);
          } else if (st.overlays.sockets && !isBounds && !isWound) {
            pushLine(lines, pos[0], pos[1], pos[2], pos[0] + hLen, pos[1], pos[2], 0.96, 0.28, 0.30, 0.96);
            pushLine(lines, pos[0], pos[1], pos[2], pos[0], pos[1] + hLen, pos[2], 0.26, 0.86, 0.44, 0.96);
            pushLine(lines, pos[0], pos[1], pos[2], pos[0], pos[1], pos[2] + hLen, 0.30, 0.62, 0.98, 0.96);
          }
        }
      }

      /* World 6-Face Push-Pull Brush Extrusion Handles */
      if (st.worldActive && st.worldExtrude && Array.isArray(st.worldExtrude.mins) && Array.isArray(st.worldExtrude.maxs)) {
        var bmn = st.worldExtrude.mins.slice(0, 3);
        var bmx = st.worldExtrude.maxs.slice(0, 3);
        if (st.worldFaceDragging && st.worldDragFace && st.worldDragFace !== 'none') {
          var df = st.worldDragFace;
          if (df === '+x') bmx[0] += st.worldDragDelta;
          else if (df === '-x') bmn[0] -= st.worldDragDelta;
          else if (df === '+y') bmx[1] += st.worldDragDelta;
          else if (df === '-y') bmn[1] -= st.worldDragDelta;
          else if (df === '+z') bmx[2] += st.worldDragDelta;
          else if (df === '-z') bmn[2] -= st.worldDragDelta;
        }
        pushAabbLines(lines, bmn, bmx, 0.98, 0.78, 0.22, 0.94);
        var cx = 0.5 * (bmn[0] + bmx[0]), cy = 0.5 * (bmn[1] + bmx[1]), cz = 0.5 * (bmn[2] + bmx[2]);
        var faces = [
          { name: '+x', c: [bmx[0], cy, cz], n: [1, 0, 0], col: [0.95, 0.32, 0.34] },
          { name: '-x', c: [bmn[0], cy, cz], n: [-1, 0, 0], col: [0.95, 0.32, 0.34] },
          { name: '+y', c: [cx, bmx[1], cz], n: [0, 1, 0], col: [0.28, 0.84, 0.46] },
          { name: '-y', c: [cx, bmn[1], cz], n: [0, -1, 0], col: [0.28, 0.84, 0.46] },
          { name: '+z', c: [cx, cy, bmx[2]], n: [0, 0, 1], col: [0.32, 0.64, 0.98] },
          { name: '-z', c: [cx, cy, bmn[2]], n: [0, 0, -1], col: [0.32, 0.64, 0.98] }
        ];
        for (var fi = 0; fi < 6; fi++) {
          var fc = faces[fi];
          var distF = Math.hypot(eye[0] - fc.c[0], eye[1] - fc.c[1], eye[2] - fc.c[2]);
          var stem = Math.max(18.0, Math.min(220.0, distF * fovScale * 44.0));
          var tip = [fc.c[0] + fc.n[0] * stem, fc.c[1] + fc.n[1] * stem, fc.c[2] + fc.n[2] * stem];
          var hot = (st.worldHoverFace === fc.name || (st.worldFaceDragging && st.worldDragFace === fc.name));
          var col = hot ? [1.0, 0.92, 0.32] : fc.col;
          pushLine(lines, fc.c[0], fc.c[1], fc.c[2], tip[0], tip[1], tip[2], col[0], col[1], col[2], 0.98);
          var gSz = stem * 0.14;
          pushAabbLines(lines, [tip[0] - gSz, tip[1] - gSz, tip[2] - gSz], [tip[0] + gSz, tip[1] + gSz, tip[2] + gSz],
                        col[0], col[1], col[2], 0.98);
        }
      }
      return lines;
    }

    function drawDynamicLines(floatArr, viewProjMat) {
      if (!gl || !gpu || !floatArr || floatArr.length < 14) return;
      var f32 = new Float32Array(floatArr);
      gl.useProgram(gpu.progColor);
      gl.uniformMatrix4fv(gpu.uColor.uViewProj, false, viewProjMat);
      gl.bindVertexArray(gpu.dynVao);
      gl.bindBuffer(gl.ARRAY_BUFFER, gpu.dynVbo);
      gl.bufferData(gl.ARRAY_BUFFER, f32, gl.DYNAMIC_DRAW);
      gl.drawArrays(gl.LINES, 0, (f32.length / 7) | 0);
      gl.bindVertexArray(null);
    }

    function drawCornerTriad(viewMat, w, h) {
      if (!gl || !gpu || w < 120 || h < 120) return;
      var sz = 54;
      gl.viewport(10, 10, sz, sz);
      /* Pure rotation projection in bottom-left gizmo viewport */
      var rx0 = viewMat[0], rx1 = viewMat[1], rx2 = viewMat[2];
      var ry0 = viewMat[4], ry1 = viewMat[5], ry2 = viewMat[6];
      var rz0 = viewMat[8], rz1 = viewMat[9], rz2 = viewMat[10];
      var s = 0.72;
      var lines = [];
      pushLine(lines, 0, 0, 0, rx0 * s, rx1 * s, -rx2 * 0.5, 0.92, 0.30, 0.32, 0.96);
      pushLine(lines, 0, 0, 0, ry0 * s, ry1 * s, -ry2 * 0.5, 0.28, 0.82, 0.45, 0.96);
      pushLine(lines, 0, 0, 0, rz0 * s, rz1 * s, -rz2 * 0.5, 0.32, 0.62, 0.98, 0.96);
      /* Small X / Y / Z tip ticks */
      pushLine(lines, rx0 * s, rx1 * s, 0, rx0 * s * 0.88 - 0.07, rx1 * s * 0.88 + 0.07, 0, 0.92, 0.30, 0.32, 0.96);
      pushLine(lines, ry0 * s, ry1 * s, 0, ry0 * s * 0.88 - 0.07, ry1 * s * 0.88 + 0.07, 0, 0.28, 0.82, 0.45, 0.96);
      pushLine(lines, rz0 * s, rz1 * s, 0, rz0 * s * 0.88 - 0.07, rz1 * s * 0.88 + 0.07, 0, 0.32, 0.62, 0.98, 0.96);

      gl.disable(gl.DEPTH_TEST);
      drawDynamicLines(lines, mat4Identity());
      gl.viewport(0, 0, w, h);
    }

    function sampleGlFramebuffer(w, h) {
      var sw = Math.min(32, w), sh = Math.min(24, h);
      var sx = Math.max(0, ((w - sw) >> 1));
      var sy = Math.max(0, ((h - sh) >> 1));
      var pix = new Uint8Array(sw * sh * 4);
      gl.readPixels(sx, sy, sw, sh, gl.RGBA, gl.UNSIGNED_BYTE, pix);
      var nonZero = 0;
      var hash = 2166136261 >>> 0;
      var minR = 255, maxR = 0, minG = 255, maxG = 0, minB = 255, maxB = 0;
      for (var i = 0; i + 3 < pix.length; i += 4) {
        var r = pix[i], g = pix[i + 1], b = pix[i + 2];
        if (r || g || b) nonZero++;
        if (r < minR) minR = r;
        if (r > maxR) maxR = r;
        if (g < minG) minG = g;
        if (g > maxG) maxG = g;
        if (b < minB) minB = b;
        if (b > maxB) maxB = b;
        hash = Math.imul(hash ^ ((r << 16) | (g << 8) | b), 16777619) >>> 0;
      }
      /* Also sample bottom-left triad patch so large dark silhouettes verify non-blank */
      var cornerPix = new Uint8Array(28 * 28 * 4);
      if (w >= 80 && h >= 80) {
        gl.readPixels(10, 10, 28, 28, gl.RGBA, gl.UNSIGNED_BYTE, cornerPix);
        for (var j = 0; j + 3 < cornerPix.length; j += 4) {
          var cr = cornerPix[j], cg = cornerPix[j + 1], cb = cornerPix[j + 2];
          if (cr < minR) minR = cr;
          if (cr > maxR) maxR = cr;
          if (cg < minG) minG = cg;
          if (cg > maxG) maxG = cg;
          if (cb < minB) minB = cb;
          if (cb > maxB) maxB = cb;
          hash = Math.imul(hash ^ ((cr << 16) | (cg << 8) | cb), 16777619) >>> 0;
        }
      }
      var span = (maxR - minR) + (maxG - minG) + (maxB - minB);
      return {
        nonBlank: nonZero > 8 && span > 16,
        checksum: hash >>> 0
      };
    }

    function renderWebGl2Now(measurePixels) {
      if (!gl || !gpu || !canvas) return;
      var t0 = performance.now();
      var dims = syncCanvasSize();
      var w = dims.w, h = dims.h;
      var isDark = document.documentElement.classList.contains('dark') ? 1 : 0;

      var ct = computeEyeAndTarget();
      var eye = ct.eye, target = ct.target;
      var dist = Math.max(1.0, Math.hypot(eye[0] - target[0], eye[1] - target[1], eye[2] - target[2]));
      var nearZ = st.worldActive ? 2.0 : Math.max(0.4, Math.min(4.0, dist * 0.01));
      var farZ = st.worldActive ? 24000.0 : Math.max(4000.0, dist * 20.0);
      var viewMat = mat4LookAtZUp(eye, target);
      var projMat = mat4Perspective(st.fov, w / Math.max(1, h), nearZ, farZ);
      var viewProj = mat4Mul(projMat, viewMat);
      var invViewProj = mat4Invert(viewProj);

      gl.viewport(0, 0, w, h);
      gl.disable(gl.SCISSOR_TEST);
      gl.depthMask(true);
      gl.clearDepth(1.0);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);

      /* 1. Fullscreen Studio Backdrop + Analytic Anti-Aliased Ground Grid & X/Y Axes */
      gl.enable(gl.DEPTH_TEST);
      gl.depthFunc(gl.ALWAYS);
      gl.depthMask(true);
      gl.disable(gl.BLEND);
      gl.disable(gl.CULL_FACE);
      gl.useProgram(gpu.progStage);
      gl.uniformMatrix4fv(gpu.uStage.uViewProj, false, viewProj);
      gl.uniformMatrix4fv(gpu.uStage.uInvViewProj, false, invViewProj);
      gl.uniform1i(gpu.uStage.uShowGrid, st.overlays.grid ? 1 : 0);
      gl.uniform1i(gpu.uStage.uIsDark, isDark);
      gl.uniform1i(gpu.uStage.uWorldMode, st.worldActive ? 1 : 0);
      var showShadow = (st.hasSubject && !st.worldActive && st.debugMode === 0 && st.shadow[2] > 0.5) ? 1 : 0;
      gl.uniform1i(gpu.uStage.uHasShadow, showShadow);
      gl.uniform4f(gpu.uStage.uShadow, st.shadow[0], st.shadow[1], Math.max(1.0, st.shadow[2]), Math.max(1.0, st.shadow[3]));
      gl.bindVertexArray(gpu.emptyVao);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      gl.bindVertexArray(null);

      /* 2. 3D Surface Meshes (Opaque/Cutout first, then Translucent) */
      gl.depthFunc(gl.LEQUAL);
      var hasRole3 = false;
      for (var rci = 0; rci < gpu.batches.length; rci++) {
        if (gpu.batches[rci].passRole === 3) { hasRole3 = true; break; }
      }

      function batchVisibleForMode(batch, mode) {
        if (mode === 3) return hasRole3 ? (batch.passRole === 3) : (batch.passRole === 0);
        if (mode === 4) return (batch.passRole === 0 || batch.passRole === 4);
        return batch.passRole === 0;
      }

      if (gpu.batches.length > 0) {
        gl.useProgram(gpu.progMesh);
        gl.uniformMatrix4fv(gpu.uMesh.uViewProj, false, viewProj);
        gl.uniform3f(gpu.uMesh.uEye, eye[0], eye[1], eye[2]);
        gl.uniform1i(gpu.uMesh.uMode, st.debugMode);
        gl.uniform1f(gpu.uMesh.uSplitX, st.splitPreview ? Math.floor(w * 0.5) : -1.0);
        gl.uniform1f(gpu.uMesh.uEmissiveGain, st.emissiveGain);
        gl.uniform1i(gpu.uMesh.uShowWire, st.overlays.wire ? 1 : 0);
        gl.uniform1i(gpu.uMesh.uShowSteep, (st.showSteep && st.scaleRefs.steepSlopes) ? 1 : 0);
        gl.uniform1i(gpu.uMesh.uIsDark, isDark);
        gl.uniform1i(gpu.uMesh.uAlbedoTex, 0);
        gl.uniform1i(gpu.uMesh.uEmissiveTex, 1);

        for (var sub = 0; sub < 2; sub++) {
          if (sub === 0) {
            gl.depthMask(true);
            gl.disable(gl.BLEND);
          } else {
            gl.depthMask(false);
            gl.enable(gl.BLEND);
            gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
          }

          for (var bi = 0; bi < gpu.batches.length; bi++) {
            var b = gpu.batches[bi];
            var isTrans = (b.alphaMode === 2);
            if ((sub === 0 && isTrans) || (sub === 1 && !isTrans)) continue;
            var visMain = batchVisibleForMode(b, st.debugMode);
            var visLeft = st.splitPreview && batchVisibleForMode(b, 0);
            if (!visMain && !visLeft) continue;

            if (st.splitPreview && (visMain !== visLeft)) {
              gl.enable(gl.SCISSOR_TEST);
              var midX = Math.floor(w * 0.5);
              if (visLeft) gl.scissor(0, 0, midX, h);
              else gl.scissor(midX, 0, w - midX, h);
            } else {
              gl.disable(gl.SCISSOR_TEST);
            }

            if (b.twosided || st.debugMode === 1 || b.passRole !== 0) {
              gl.disable(gl.CULL_FACE);
            } else {
              gl.enable(gl.CULL_FACE);
              gl.cullFace(gl.BACK);
            }

            var aTex = (b.albedoTex >= 0 && b.albedoTex < gpu.textures.length) ? gpu.textures[b.albedoTex] : null;
            var eTex = (b.emissiveTex >= 0 && b.emissiveTex < gpu.textures.length) ? gpu.textures[b.emissiveTex] : null;
            gl.activeTexture(gl.TEXTURE0);
            gl.bindTexture(gl.TEXTURE_2D, aTex || gpu.whiteTex);
            gl.activeTexture(gl.TEXTURE1);
            gl.bindTexture(gl.TEXTURE_2D, eTex || gpu.whiteTex);
            gl.uniform1i(gpu.uMesh.uHasAlbedoTex, aTex ? 1 : 0);
            gl.uniform1i(gpu.uMesh.uHasEmissiveTex, eTex ? 1 : 0);
            gl.uniform1i(gpu.uMesh.uAlphaMode, b.alphaMode);
            gl.uniform1f(gpu.uMesh.uAlphaCutoff, b.alphaCutoff);

            gl.bindVertexArray(b.vao);
            gl.drawArrays(gl.TRIANGLES, 0, b.vertCount);
          }
        }
        gl.disable(gl.SCISSOR_TEST);
        gl.bindVertexArray(null);
      }

      /* 3. Translucent World Volumes / Navmesh / Splash Spheres */
      gl.disable(gl.CULL_FACE);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      gl.depthMask(false);
      if (gpu.transTris && gpu.transTris.count > 0) {
        gl.useProgram(gpu.progColor);
        gl.uniformMatrix4fv(gpu.uColor.uViewProj, false, viewProj);
        gl.bindVertexArray(gpu.transTris.vao);
        gl.drawArrays(gl.TRIANGLES, 0, gpu.transTris.count);
        gl.bindVertexArray(null);
      }

      /* 4. Depth-Tested 3D Lines (Trajectories, Vector Arrows, Z-Axis, Sculpt Ring) */
      if (gpu.depthLines && gpu.depthLines.count > 0) {
        gl.useProgram(gpu.progColor);
        gl.uniformMatrix4fv(gpu.uColor.uViewProj, false, viewProj);
        gl.bindVertexArray(gpu.depthLines.vao);
        gl.drawArrays(gl.LINES, 0, gpu.depthLines.count);
        gl.bindVertexArray(null);
      }
      var dynDepth = buildDynamicDepthLines();
      if (dynDepth.length > 0) {
        drawDynamicLines(dynDepth, viewProj);
      }

      /* 5. Glowing 3D Point Sprites (Lights & FX Particles) */
      if (gpu.points && gpu.points.count > 0) {
        gl.useProgram(gpu.progPoint);
        gl.uniformMatrix4fv(gpu.uPoint.uViewProj, false, viewProj);
        gl.uniform1f(gpu.uPoint.uViewportH, h);
        gl.uniform1f(gpu.uPoint.uProjScale, projMat[5]);
        gl.bindVertexArray(gpu.points.vao);
        gl.drawArrays(gl.POINTS, 0, gpu.points.count);
        gl.bindVertexArray(null);
      }

      /* 6. X-Ray Spatial Gizmos & 6-Face Extrusion Handles */
      gl.disable(gl.DEPTH_TEST);
      if (gpu.xrayLines && gpu.xrayLines.count > 0 && gizmosVisible()) {
        gl.useProgram(gpu.progColor);
        gl.uniformMatrix4fv(gpu.uColor.uViewProj, false, viewProj);
        gl.bindVertexArray(gpu.xrayLines.vao);
        gl.drawArrays(gl.LINES, 0, gpu.xrayLines.count);
        gl.bindVertexArray(null);
      }
      var dynXray = buildDynamicXrayLines(eye, h);
      if (dynXray.length > 0) {
        drawDynamicLines(dynXray, viewProj);
      }

      /* 7. Split-Preview Vertical Divider Line */
      if (st.splitPreview) {
        drawDynamicLines([0.0, -1.0, 0.0, 0.95, 0.76, 0.25, 0.85, 0.0, 1.0, 0.0, 0.95, 0.76, 0.25, 0.85], mat4Identity());
      }

      /* 8. Corner XYZ Orientation Triad */
      drawCornerTriad(viewMat, w, h);
      gl.depthMask(true);

      if (measurePixels) {
        var sample = sampleGlFramebuffer(w, h);
        st.lastNonBlank = sample.nonBlank;
        st.lastChecksum = sample.checksum;
      } else if (st.framesRendered === 0) {
        st.lastNonBlank = true;
      }

      st.lastFrameMs = performance.now() - t0;
      st.framesRendered++;
      updateFooter();
    }

    function scheduleGpuDraw() {
      if (!gpu) {
        requestFrameFallback2D();
        return;
      }
      if (st.drawRafId) return;
      st.drawRafId = requestAnimationFrame(function () {
        st.drawRafId = 0;
        var needPixels = (st.waiters.length > 0 || st.framesRendered === 0);
        renderWebGl2Now(needPixels);
        flushWaiters();
      });
    }

    function fetchSceneAndDraw() {
      if (!gpu) return requestFrameFallback2D();
      if (st.sceneInFlight) {
        st.sceneQueued = true;
        return;
      }
      st.sceneInFlight = true;
      var seq = ++st.sceneSeq;
      var assetParam = st.worldActive ? '__world__' : (st.targetAsset || '');
      var url = '/api/viewport.scene?asset=' + encodeURIComponent(assetParam) +
                '&f=' + st.previewFrame + '&tf=' + st.previewTotalFrames +
                '&seq=' + seq;
      st.sceneFetchCount++;
      fetch(url, { cache: 'no-store' })
        .then(function (resp) {
          if (!resp.ok) throw new Error('viewport.scene HTTP ' + resp.status);
          return resp.arrayBuffer();
        })
        .then(function (buf) {
          parseAndUploadDfvs(buf);
          renderWebGl2Now(true);
        })
        .catch(function () {
          st.sceneLoaded = true;
          st.sceneDirty = false;
          renderWebGl2Now(true);
        })
        .finally(function () {
          st.sceneInFlight = false;
          if (st.sceneQueued) {
            st.sceneQueued = false;
            fetchSceneAndDraw();
          } else {
            flushWaiters();
          }
        });
    }

    /* Fallback 2D canvas streamer used ONLY if getContext('webgl2') returned null */
    function sampleCanvasStats2D(rgba, w, h) {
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
      return { nonBlank: nonZero > 8 && span > 24, checksum: hash };
    }

    function requestFrameFallback2D() {
      if (!canvas || !ctx2d) return Promise.resolve(getStats());
      if (st.inFlight) {
        st.queued = true;
        return new Promise(function (resolve) { st.waiters.push(resolve); });
      }
      st.inFlight = true;
      st.rgbaFetchCount++;
      var dims = syncCanvasSize();
      var ct = computeEyeAndTarget();
      var assetParam = st.worldActive ? '__world__' : (st.targetAsset || '');
      var url = '/api/viewport.rgba?w=' + dims.w + '&h=' + dims.h +
                '&ex=' + ct.eye[0].toFixed(2) + '&ey=' + ct.eye[1].toFixed(2) + '&ez=' + ct.eye[2].toFixed(2) +
                '&tx=' + ct.target[0].toFixed(2) + '&ty=' + ct.target[1].toFixed(2) + '&tz=' + ct.target[2].toFixed(2) +
                '&fov=' + st.fov.toFixed(1) + '&mode=' + st.debugMode +
                '&grid=' + (st.overlays.grid ? 1 : 0) + '&bounds=' + (st.overlays.bounds ? 1 : 0) +
                '&wire=' + (st.overlays.wire ? 1 : 0) + '&sockets=' + (st.overlays.sockets ? 1 : 0) +
                '&t=' + st.timeS.toFixed(3) + '&f=' + st.previewFrame + '&tf=' + st.previewTotalFrames +
                '&asset=' + encodeURIComponent(assetParam);

      return new Promise(function (resolve) {
        st.waiters.push(resolve);
        fetch(url, { cache: 'no-store' })
          .then(function (resp) {
            var src = resp.headers.get('X-Viewport-Source') || 'empty';
            var rw = parseInt(resp.headers.get('X-Viewport-Width') || String(dims.w), 10);
            var rh = parseInt(resp.headers.get('X-Viewport-Height') || String(dims.h), 10);
            var tris = parseInt(resp.headers.get('X-Viewport-Tris') || '0', 10) || 0;
            var surfs = parseInt(resp.headers.get('X-Viewport-Surfaces') || '0', 10) || 0;
            return resp.arrayBuffer().then(function (buf) {
              return { buf: buf, src: src, w: rw, h: rh, tris: tris, surfs: surfs };
            });
          })
          .then(function (res) {
            if (res.buf && res.buf.byteLength === res.w * res.h * 4) {
              if (canvas.width !== res.w || canvas.height !== res.h) {
                canvas.width = res.w;
                canvas.height = res.h;
              }
              var clamped = new Uint8ClampedArray(res.buf);
              ctx2d.putImageData(new ImageData(clamped, res.w, res.h), 0, 0);
              var sample = sampleCanvasStats2D(clamped, res.w, res.h);
              st.lastSource = res.src;
              st.statusLabel = res.tris > 0 ? res.src : 'Empty stage';
              st.lastTris = res.tris;
              st.lastSurfaces = res.surfs;
              st.lastNonBlank = sample.nonBlank;
              st.lastChecksum = sample.checksum;
              st.framesRendered++;
              updateFooter();
            }
          })
          .catch(function () {})
          .finally(function () {
            st.inFlight = false;
            if (st.queued) {
              st.queued = false;
              requestFrameFallback2D();
            } else {
              flushWaiters();
            }
          });
      });
    }

    function requestFrame(forceSceneReload) {
      if (!canvas) return Promise.resolve(getStats());
      if (!gpu) return requestFrameFallback2D();
      if (forceSceneReload) st.sceneDirty = true;
      return new Promise(function (resolve) {
        st.waiters.push(resolve);
        if (!st.sceneLoaded || st.sceneDirty) {
          fetchSceneAndDraw();
        } else {
          scheduleGpuDraw();
        }
      });
    }

    function invalidateScene(autoFrame) {
      st.sceneDirty = true;
      if (autoFrame) st.sceneAutoFrame = true;
      return requestFrame(true);
    }

    function requestWalkStep(fwd, right) {
      if (st.walkStepInFlight) return;
      st.walkStepInFlight = true;
      if (!postHost({
        cmd: 'viewportWalkStep',
        x: st.walkEye[0],
        y: st.walkEye[1],
        z: st.walkEye[2],
        yaw: st.yawDeg,
        pitch: st.pitchDeg,
        forward: fwd,
        right: right
      })) {
        st.walkStepInFlight = false;
        var yawR = st.yawDeg * (Math.PI / 180.0);
        st.walkEye[0] += Math.cos(yawR) * fwd + Math.sin(yawR) * right;
        st.walkEye[1] += Math.sin(yawR) * fwd - Math.cos(yawR) * right;
        st.walkEye[2] = st.walkFloorZ + DOOM_EYE_HEIGHT;
        updateFooter();
        scheduleGpuDraw();
      }
    }

    function ensureWalkLoop() {
      if (st.walkRafId || st.camView !== 'walk') return;
      var lastTs = performance.now();
      function tick(now) {
        if (st.camView !== 'walk') { st.walkRafId = 0; return; }
        var anyKey = st.walkKeys.w || st.walkKeys.a || st.walkKeys.s || st.walkKeys.d;
        if (!anyKey) { st.walkRafId = 0; return; }
        var dt = Math.min(0.08, (now - lastTs) * 0.001);
        lastTs = now;
        var speed = (st.walkKeys.shift ? 520.0 : 320.0) * dt;
        var fwd = (st.walkKeys.w ? speed : 0.0) - (st.walkKeys.s ? speed : 0.0);
        var right = (st.walkKeys.d ? speed : 0.0) - (st.walkKeys.a ? speed : 0.0);
        if (fwd !== 0.0 || right !== 0.0) {
          requestWalkStep(fwd, right);
        }
        st.walkRafId = requestAnimationFrame(tick);
      }
      st.walkRafId = requestAnimationFrame(tick);
    }

    function applyCameraDragDelta(dx, dy, isPan) {
      if (dx === 0 && dy === 0) return;
      if (st.camView === 'walk') {
        st.yawDeg -= dx * 0.32;
        st.pitchDeg = Math.max(-82.0, Math.min(82.0, st.pitchDeg - dy * 0.28));
        updateFooter();
        scheduleGpuDraw();
        return;
      }
      if (isPan) {
        var yaw = st.yawDeg * (Math.PI / 180.0);
        var panScale = st.dist * 0.0022 * (st.fov / 50.0);
        st.target[0] += Math.sin(yaw) * dx * panScale;
        st.target[1] -= Math.cos(yaw) * dx * panScale;
        st.target[2] += dy * panScale;
      } else {
        st.yawDeg -= dx * 0.45;
        st.pitchDeg = Math.max(-78.0, Math.min(89.0, st.pitchDeg + dy * 0.35));
        if (st.camView !== 'perspective') {
          st.camView = 'perspective';
          st.fov = st.worldActive ? 52.0 : 50.0;
          st.dist = st.worldActive ? Math.min(st.dist, 2200.0) : Math.min(st.dist, 220.0);
          var sel = byId('viewportCameraSelect');
          if (sel) sel.value = 'perspective';
        }
      }
      updateFooter();
      scheduleGpuDraw();
    }

    function orbitDelta(deltaYawDeg, deltaPitchDeg) {
      st.yawDeg += Number(deltaYawDeg || 0);
      st.pitchDeg = Math.max(-78.0, Math.min(89.0, st.pitchDeg + Number(deltaPitchDeg || 0)));
      updateFooter();
      return requestFrame(false);
    }

    function sendGizmoPick(op, clientX, clientY) {
      var pt = canvasLocalXY(clientX, clientY);
      return postHost({
        cmd: 'viewportGizmoPick',
        op: op,
        reqSeq: op === 'down' ? (++st.pickSeq) : st.pickSeq,
        asset: st.targetAsset || '',
        mode: st.debugMode,
        overlays: overlayMask(),
        cam: cameraPayload(),
        w: pt.w,
        h: pt.h,
        x: pt.x,
        y: pt.y
      });
    }

    function sendWorldPick(op, clientX, clientY) {
      var pt = canvasLocalXY(clientX, clientY);
      return postHost({
        cmd: 'viewportWorldPick',
        op: op,
        reqSeq: op === 'down' ? (++st.pickSeq) : st.pickSeq,
        cam: cameraPayload(),
        w: pt.w,
        h: pt.h,
        x: pt.x,
        y: pt.y
      });
    }

    function sendTerrainRay(cmdName, op, clientX, clientY) {
      var pt = canvasLocalXY(clientX, clientY);
      return postHost({
        cmd: cmdName,
        op: op,
        reqSeq: op === 'down' ? (++st.pickSeq) : st.pickSeq,
        cam: cameraPayload(),
        w: pt.w,
        h: pt.h,
        x: pt.x,
        y: pt.y
      });
    }

    function sendSculptStroke(centerXY, endXY, commit) {
      postHost({
        cmd: 'worldeditSculpt',
        roomName: st.worldRoomName,
        commit: !!commit,
        stroke: {
          op: st.sculptOpts.op,
          terrainId: st.sculptOpts.terrainId,
          center_xy: [centerXY[0], centerXY[1]],
          end_xy: [endXY[0], endXY[1]],
          radius: st.sculptOpts.radius,
          strength: st.sculptOpts.strength,
          target_z: st.sculptOpts.targetZ,
          paint_layer: st.sculptOpts.paintLayer,
          seed: st.sculptOpts.seed
        }
      });
    }

    function dispatchHoverPick(clientX, clientY) {
      if (st.worldActive) {
        if (st.camView === 'walk') return;
        if (st.hoverInFlight) {
          st.queuedHoverXY = [clientX, clientY];
          return;
        }
        st.hoverInFlight = true;
        var sent = (st.worldTool === 'terrainSculpt')
          ? sendTerrainRay('viewportTerrainHover', 'hover', clientX, clientY)
          : sendWorldPick('hover', clientX, clientY);
        if (!sent) st.hoverInFlight = false;
        return;
      }
      if (!gizmosVisible()) return;
      if (st.hoverInFlight) {
        st.queuedHoverXY = [clientX, clientY];
        return;
      }
      st.hoverInFlight = true;
      if (!sendGizmoPick('hover', clientX, clientY)) {
        st.hoverInFlight = false;
      }
    }

    function dispatchGizmoDrag(clientX, clientY) {
      if (!st.gizmoDragging) return;
      if (st.dragInFlight) {
        st.queuedDragXY = [clientX, clientY];
        return;
      }
      st.dragInFlight = true;
      var pt = canvasLocalXY(clientX, clientY);
      if (!postHost({
        cmd: 'viewportGizmoDrag',
        cam: cameraPayload(),
        w: pt.w,
        h: pt.h,
        x: pt.x,
        y: pt.y
      })) {
        st.dragInFlight = false;
      }
    }

    function dispatchWorldFaceDrag(clientX, clientY) {
      if (!st.worldFaceDragging) return;
      if (st.dragInFlight) {
        st.queuedDragXY = [clientX, clientY];
        return;
      }
      st.dragInFlight = true;
      var pt = canvasLocalXY(clientX, clientY);
      if (!postHost({
        cmd: 'viewportWorldDrag',
        cam: cameraPayload(),
        w: pt.w,
        h: pt.h,
        x: pt.x,
        y: pt.y
      })) {
        st.dragInFlight = false;
      }
    }

    function dispatchTerrainMove(clientX, clientY) {
      if (!st.terrainSculpting) return;
      if (st.terrainInFlight) {
        st.queuedTerrainXY = [clientX, clientY];
        return;
      }
      st.terrainInFlight = true;
      if (!sendTerrainRay('viewportTerrainPick', 'move', clientX, clientY)) {
        st.terrainInFlight = false;
      }
    }

    function syncCursor() {
      if (!canvas) return;
      if (st.gizmoDragging || st.worldFaceDragging) {
        canvas.style.cursor = 'grabbing';
      } else if (st.worldActive && st.worldTool === 'terrainSculpt') {
        canvas.style.cursor = 'crosshair';
      } else if (st.worldActive && st.worldHoverFace && st.worldHoverFace !== 'none') {
        canvas.style.cursor = 'grab';
      } else if (gizmosVisible() && st.activeHandle && st.activeHandle !== 'none') {
        canvas.style.cursor = 'grab';
      } else {
        canvas.style.cursor = '';
      }
    }

    function setDebugMode(mode) {
      var m = Math.max(0, Math.min(9, parseInt(mode, 10) || 0));
      st.debugMode = m;
      var sel = byId('viewportPassSelect');
      if (sel && String(sel.value) !== String(m)) {
        sel.value = String(m);
      }
      if (m === 9 && !st.worldActive) {
        postHost({ cmd: 'gizmoList', relPath: st.targetAsset || '' });
      }
      syncCursor();
      updateFooter();
      return requestFrame(false);
    }

    function setCameraPreset(view) {
      var key = CAMERA_PRESETS[view] ? view : 'perspective';
      var preset = CAMERA_PRESETS[key];
      st.camView = key;
      st.yawDeg = preset.yaw;
      st.pitchDeg = preset.pitch;
      st.fov = st.worldActive ? preset.worldFov : preset.fov;
      if (st.worldActive) {
        st.dist = preset.worldDist;
        st.target = [0.0, 0.0, 88.0];
      } else if (st.hasSubject) {
        var cx = 0.5 * (st.boundsMin[0] + st.boundsMax[0]);
        var cy = 0.5 * (st.boundsMin[1] + st.boundsMax[1]);
        var cz = 0.5 * (st.boundsMin[2] + st.boundsMax[2]);
        var rad = 0.5 * Math.hypot(
          Math.max(1.0, st.boundsMax[0] - st.boundsMin[0]),
          Math.max(1.0, st.boundsMax[1] - st.boundsMin[1]),
          Math.max(1.0, st.boundsMax[2] - st.boundsMin[2])
        );
        st.target = [cx, cy, cz];
        st.dist = (key === 'perspective')
          ? Math.max(42.0, Math.min(1200.0, rad * 2.35))
          : Math.max(120.0, Math.min(3600.0, rad * 6.5));
      } else {
        st.dist = preset.dist;
        st.target = [0.0, 0.0, 26.0];
      }
      var sel = byId('viewportCameraSelect');
      if (sel && sel.value !== st.camView) sel.value = st.camView;
      if (key === 'walk') {
        if (st.turntable) setTurntable(false);
        requestWalkStep(0.0, 0.0);
      }
      syncCursor();
      updateFooter();
      return requestFrame(false);
    }

    function setCameraView(view) {
      return setCameraPreset(view);
    }

    function setOverlay(name, on) {
      if (!(name in st.overlays)) return requestFrame(false);
      st.overlays[name] = !!on;
      var ids = { grid: 'btnVpGrid', bounds: 'btnVpBounds', wire: 'btnVpWire', sockets: 'btnVpSockets' };
      var btn = byId(ids[name]);
      if (btn) {
        btn.setAttribute('aria-pressed', st.overlays[name] ? 'true' : 'false');
        btn.classList.toggle('active', st.overlays[name]);
      }
      if (!st.worldActive && st.overlays[name] && (name === 'sockets' || name === 'bounds')) {
        postHost({ cmd: 'gizmoList', relPath: st.targetAsset || '' });
      }
      if (!gizmosVisible()) {
        st.activeHandle = 'none';
      }
      syncCursor();
      updateFooter();
      return requestFrame(false);
    }

    function toggleOverlay(name) {
      return setOverlay(name, !st.overlays[name]);
    }

    function setTurntable(on) {
      st.turntable = !!on;
      var turnBtn = byId('btnTurntable');
      if (turnBtn) {
        turnBtn.setAttribute('aria-pressed', st.turntable ? 'true' : 'false');
        turnBtn.classList.toggle('active', st.turntable);
      }
      var menuTurn = byId('menuViewTurntable');
      if (menuTurn) menuTurn.setAttribute('aria-checked', st.turntable ? 'true' : 'false');
      if (st.turntable && !st.rafId) {
        var lastTs = performance.now();
        var step = function (now) {
          if (!st.turntable) { st.rafId = 0; return; }
          var dt = Math.min(0.1, (now - lastTs) * 0.001);
          lastTs = now;
          st.yawDeg = (st.yawDeg + dt * 28.0) % 360.0;
          st.timeS += dt;
          scheduleGpuDraw();
          st.rafId = requestAnimationFrame(step);
        };
        st.rafId = requestAnimationFrame(step);
      }
    }

    function toggleTurntable() {
      setTurntable(!st.turntable);
      return st.turntable;
    }

    function resetCamera() {
      return setCameraPreset(st.camView || 'perspective');
    }

    function activateWorldCameraFrame(enableWorld) {
      var prev = st.worldActive;
      st.worldActive = !!enableWorld;
      if (st.worldActive !== prev) {
        st.sceneDirty = true;
      }
      if (st.worldActive && !prev) {
        if (st.camView !== 'walk' && st.dist < 320.0) {
          var wp = CAMERA_PRESETS[st.camView] || CAMERA_PRESETS.perspective;
          st.dist = wp.worldDist;
          st.fov = wp.worldFov;
          st.target = [0.0, 0.0, 88.0];
        }
        st.worldFramed = true;
      } else if (!st.worldActive && prev) {
        if (st.camView === 'walk') {
          st.camView = 'perspective';
          var sel = byId('viewportCameraSelect');
          if (sel) sel.value = 'perspective';
        }
        var ap = CAMERA_PRESETS[st.camView] || CAMERA_PRESETS.perspective;
        st.dist = ap.dist;
        st.fov = ap.fov;
        st.target = [0.0, 0.0, 26.0];
        st.worldHoverFace = 'none';
      }
      syncCursor();
      updateFooter();
    }

    function setWorldActive(enableWorld) {
      var on = !!enableWorld;
      activateWorldCameraFrame(on);
      postHost({ cmd: 'viewportSetWorldActive', active: on });
      if (!on) st.sceneAutoFrame = true;
      return invalidateScene(!on);
    }

    function setTargetAsset(relPath, forceReload) {
      var next = String(relPath || '');
      var changed = (next !== st.targetAsset) || !!forceReload;
      st.targetAsset = next;
      var isWorldFile = /(\.world\.json)$/i.test(next);
      if (isWorldFile) {
        activateWorldCameraFrame(true);
        postHost({ cmd: 'viewportSetWorldActive', active: true });
      } else if (st.worldActive) {
        activateWorldCameraFrame(false);
        postHost({ cmd: 'viewportSetWorldActive', active: false });
      }
      if (changed) {
        st.sceneDirty = true;
        st.sceneAutoFrame = true;
        st.previewFrame = 0;
        st.previewTotalFrames = 0;
        if (!st.worldActive) {
          st.activeGizmo = null;
          st.activeHandle = 'none';
          postHost({ cmd: 'gizmoList', relPath: st.targetAsset });
        }
      }
      syncCursor();
      updateFooter();
      return requestFrame(changed);
    }

    function setSplitPreview(on) {
      st.splitPreview = !!on;
      var badge = byId('viewportSplitBadge');
      if (badge) badge.hidden = !st.splitPreview;
      return requestFrame(false);
    }

    function flushFrameRpc() {
      if (st.frameRpcInFlight || !st.queuedPreviewFrame) return;
      var req = st.queuedPreviewFrame;
      st.queuedPreviewFrame = null;
      st.frameRpcInFlight = true;
      if (!postHost({ cmd: 'viewportSetFrame', frame: req.frame, totalFrames: req.totalFrames, animPath: req.animPath || '' })) {
        st.frameRpcInFlight = false;
        invalidateScene(false).then(function (stats) {
          var list = st.frameWaiters.slice();
          st.frameWaiters.length = 0;
          for (var i = 0; i < list.length; i++) list[i](stats);
        });
      }
    }

    function setPreviewFrame(frame, totalFrames, animPath) {
      var total = Math.max(0, parseInt(totalFrames, 10) || 0);
      var f = total > 0 ? Math.max(0, Math.min(total, parseInt(frame, 10) || 0)) : 0;
      var ap = typeof animPath === 'string' ? animPath : '';
      st.previewFrame = f;
      st.previewTotalFrames = total;
      st.previewAnimPath = ap;
      updateFooter();
      return new Promise(function (resolve) {
        st.frameWaiters.push(resolve);
        st.queuedPreviewFrame = { frame: f, totalFrames: total, animPath: ap };
        flushFrameRpc();
      });
    }

    function listGizmos(relPath) {
      postHost({ cmd: 'gizmoList', relPath: typeof relPath === 'string' ? relPath : (st.targetAsset || '') });
    }

    function setWorldTool(mode, toolOpts) {
      var m = String(mode || 'select');
      if (m === 'sculpt') m = 'terrainSculpt';
      st.worldTool = m;
      var o = toolOpts && typeof toolOpts === 'object' ? toolOpts : {};
      if (m === 'none') {
        activateWorldCameraFrame(false);
      } else {
        activateWorldCameraFrame(true);
      }
      if (typeof o.roomName === 'string' && o.roomName) st.worldRoomName = o.roomName;
      if (typeof o.navHull === 'string' && o.navHull) st.worldNavHull = o.navHull;
      if (typeof o.grid === 'number' || typeof o.snapGrid === 'number') {
        st.worldGridSnap = Math.max(1.0, Number(o.grid || o.snapGrid || 16.0));
      }
      if (typeof o.selectedId === 'string') st.worldSelectedId = o.selectedId;
      if (typeof o.brushOp === 'string' || typeof o.op === 'string') st.sculptOpts.op = String(o.brushOp || o.op);
      if (typeof o.terrainId === 'string') st.sculptOpts.terrainId = o.terrainId;
      if (typeof o.radius === 'number') st.sculptOpts.radius = Math.max(8.0, o.radius);
      if (typeof o.strength === 'number') st.sculptOpts.strength = o.strength;
      if (typeof o.targetZ === 'number' || typeof o.target_z === 'number') {
        st.sculptOpts.targetZ = Number(o.targetZ != null ? o.targetZ : o.target_z);
      }
      if (o.paintLayer != null || o.paint_layer != null) {
        var pl = o.paintLayer != null ? o.paintLayer : o.paint_layer;
        var layerMap = { rock: 0, ash_dirt: 1, ash: 1, tech_metal: 2, metal: 2, hell_lava: 3, lava: 3 };
        st.sculptOpts.paintLayer = typeof pl === 'string' ? (layerMap[pl] || 0) : (parseInt(pl, 10) || 0);
      }
      if (typeof o.seed === 'number') st.sculptOpts.seed = o.seed >>> 0;
      if (m === 'walk') {
        setCameraPreset('walk');
      }
      postHost({ cmd: 'viewportSetWorldTool', mode: m, opts: o });
      syncCursor();
      updateFooter();
      return requestFrame(false);
    }

    function setWorldScene(previewObj) {
      if (!previewObj) {
        activateWorldCameraFrame(false);
        postHost({ cmd: 'viewportSetWorldScene', scene: null });
        return invalidateScene(true);
      }
      if (typeof previewObj.roomName === 'string' && previewObj.roomName) {
        st.worldRoomName = previewObj.roomName;
      } else if (typeof previewObj.room_name === 'string' && previewObj.room_name) {
        st.worldRoomName = previewObj.room_name;
      }
      if (typeof previewObj.navHull === 'string' && previewObj.navHull) {
        st.worldNavHull = previewObj.navHull;
      } else if (typeof previewObj.nav_hull === 'string' && previewObj.nav_hull) {
        st.worldNavHull = previewObj.nav_hull;
      }
      activateWorldCameraFrame(true);
      postHost({
        cmd: 'viewportSetWorldScene',
        roomName: st.worldRoomName,
        scene: previewObj
      });
      return invalidateScene(false);
    }

    function syncOverlayUi() {
      var pill = document.getElementById('vpActiveOverlayPill');
      var lbl = document.getElementById('vpActiveOverlayLabel');
      var foot = document.getElementById('vpOverlayFoot');
      var desc = document.getElementById('vpOverlayActiveDesc');
      var dom = st.composerDomain || '';
      var labels = {
        enemy:  { short: 'Overlay: Projectile Arcs', long: 'Orange curves preview ranged projectile arc, burst fan, and splash radius.' },
        weapon: { short: 'Overlay: Spread Cone',     long: 'Cyan rays preview weapon pellet spread and recoil drift at target range.' },
        fx:     { short: 'Overlay: Vector Field',    long: 'Arrows preview .fga particle flow velocity and direction.' }
      };
      var info = labels[dom] || null;
      if (pill) pill.hidden = !info;
      if (lbl && info) lbl.textContent = info.short;
      if (foot) foot.hidden = !info;
      if (desc) desc.textContent = info ? info.long : 'No tool preview overlay active.';

      var gChk = document.getElementById('ovChkGrid');
      var bChk = document.getElementById('ovChkBounds');
      var wChk = document.getElementById('ovChkWire');
      var sChk = document.getElementById('ovChkSockets');
      var hChk = document.getElementById('ovChkHits');
      if (gChk) gChk.checked = !!st.overlays.grid;
      if (bChk) bChk.checked = !!st.overlays.bounds;
      if (wChk) wChk.checked = !!st.overlays.wire;
      if (sChk) sChk.checked = !!st.overlays.sockets;
      if (hChk) hChk.checked = (st.debugMode === 9);
    }

    function setComposerOverlay(domain, previewObj) {
      var dom = String(domain || '').toLowerCase();
      st.composerDomain = (dom === 'none') ? '' : dom;
      if (st.composerDomain && st.composerDomain !== 'hud') {
        activateWorldCameraFrame(false);
      }
      syncOverlayUi();
      postHost({
        cmd: 'viewportSetComposerOverlay',
        domain: st.composerDomain,
        overlay: previewObj || {}
      });
      return invalidateScene(false);
    }

    function setScaleRefs(flags) {
      var f = flags && typeof flags === 'object' ? flags : {};
      Object.keys(f).forEach(function (k) {
        if (k in st.scaleRefs) st.scaleRefs[k] = !!f[k];
      });
      postHost({ cmd: 'viewportSetScaleRefs', flags: f });
      return invalidateScene(false);
    }

    function onHostMessage(msg) {
      if (!msg || !msg.kind) return;

      if (msg.kind === 'viewportFrameSet') {
        st.frameRpcInFlight = false;
        if (st.queuedPreviewFrame) {
          flushFrameRpc();
          return;
        }
        invalidateScene(false).then(function (stats) {
          var list = st.frameWaiters.slice();
          st.frameWaiters.length = 0;
          for (var i = 0; i < list.length; i++) {
            try { list[i](stats); } catch (e) {}
          }
        });
        return;
      }

      if (msg.kind === 'worldeditScene') {
        if (msg.roomName) st.worldRoomName = msg.roomName;
        if (msg.navHull) st.worldNavHull = msg.navHull;
        if (msg.selectedId) st.worldSelectedId = msg.selectedId;
        activateWorldCameraFrame(true);
        invalidateScene(false);
        return;
      }

      if (msg.kind === 'worldeditSculpted' || msg.kind === 'viewportWorldUpdated') {
        invalidateScene(false);
        return;
      }

      if (msg.kind === 'viewportComposerUpdated') {
        if (st.composerDomain && st.composerDomain !== 'hud') {
          invalidateScene(false);
        }
        return;
      }

      if (msg.kind === 'composerDocLoaded' || msg.kind === 'composerPreviewResult' || msg.kind === 'composerCompileResult') {
        if (msg.domain && msg.domain !== 'hud') {
          st.composerDomain = msg.domain;
          activateWorldCameraFrame(false);
          invalidateScene(false);
        }
        return;
      }

      if (msg.kind === 'fileSaved' && msg.ok) {
        invalidateScene(false);
        return;
      }

      if (msg.kind === 'viewportWalkPose') {
        st.walkStepInFlight = false;
        if (Array.isArray(msg.eye) && msg.eye.length >= 3) {
          st.walkEye = [Number(msg.eye[0]), Number(msg.eye[1]), Number(msg.eye[2])];
        }
        if (typeof msg.floorZ === 'number') st.walkFloorZ = msg.floorZ;
        updateFooter();
        scheduleGpuDraw();
        return;
      }

      if (msg.kind === 'viewportWorldPicked') {
        if (msg.op === 'hover') {
          st.hoverInFlight = false;
          if (!st.pointerDown && !st.worldFaceDragging) {
            st.worldHoverFace = msg.hitFace ? (msg.face || 'none') : 'none';
            if (typeof msg.label === 'string') st.worldLabel = msg.label;
            syncCursor();
            updateFooter();
            if (msg.changed) scheduleGpuDraw();
          }
          if (st.queuedHoverXY && !st.pointerDown && !st.worldFaceDragging) {
            var wqh = st.queuedHoverXY;
            st.queuedHoverXY = null;
            dispatchHoverPick(wqh[0], wqh[1]);
          } else {
            st.queuedHoverXY = null;
          }
          return;
        }

        if (msg.op === 'select') {
          if (msg.selectedId) st.worldSelectedId = msg.selectedId;
          if (typeof msg.label === 'string') st.worldLabel = msg.label;
          updateFooter();
          invalidateScene(false);
          try {
            window.dispatchEvent(new CustomEvent('doomforge:worldSelect', { detail: { id: st.worldSelectedId } }));
          } catch (e) {}
          return;
        }

        if (msg.op === 'down' && msg.reqSeq === st.pickSeq) {
          st.worldPickPending = false;
          if (!st.pointerDown) {
            if (msg.hitFace) postHost({ cmd: 'viewportWorldCancel' });
            return;
          }
          if (msg.hitFace) {
            if (st.turntable) setTurntable(false);
            st.worldFaceDragging = true;
            st.dragging = false;
            st.worldDragItemId = msg.itemId || st.worldSelectedId;
            st.worldDragFace = msg.face || '+x';
            st.worldDragDelta = 0.0;
            st.worldDragMoved = false;
            st.worldHoverFace = st.worldDragFace;
            if (typeof msg.label === 'string') st.worldLabel = msg.label;
            syncCursor();
            updateFooter();
            scheduleGpuDraw();
            if (st.latestX !== st.downX || st.latestY !== st.downY) {
              dispatchWorldFaceDrag(st.latestX, st.latestY);
            }
          } else {
            st.worldFaceDragging = false;
            st.worldClickCandidateId = msg.hitItem ? (msg.itemId || '') : '';
            st.dragging = true;
            st.dragPan = false;
            st.lastX = st.latestX;
            st.lastY = st.latestY;
            applyCameraDragDelta(st.latestX - st.downX, st.latestY - st.downY, false);
          }
        }
        return;
      }

      if (msg.kind === 'viewportWorldDragged') {
        st.dragInFlight = false;
        if (typeof msg.delta === 'number') st.worldDragDelta = msg.delta;
        if (typeof msg.moved === 'boolean') st.worldDragMoved = msg.moved;
        if (typeof msg.label === 'string') st.worldLabel = msg.label;
        updateFooter();
        scheduleGpuDraw();
        if (st.queuedDragXY && st.worldFaceDragging) {
          var wqd = st.queuedDragXY;
          st.queuedDragXY = null;
          dispatchWorldFaceDrag(wqd[0], wqd[1]);
        } else {
          st.queuedDragXY = null;
        }
        return;
      }

      if (msg.kind === 'viewportWorldCancelled') {
        st.worldDragDelta = 0.0;
        if (typeof msg.label === 'string') st.worldLabel = msg.label;
        syncCursor();
        updateFooter();
        scheduleGpuDraw();
        return;
      }

      if (msg.kind === 'viewportTerrainHit') {
        if (msg.op === 'hover') {
          st.hoverInFlight = false;
          if (msg.hit && Array.isArray(msg.pos)) {
            st.sculptCursorPos = [Number(msg.pos[0]), Number(msg.pos[1]), Number(msg.pos[2])];
            st.worldLabel = 'Terrain (' + Math.round(msg.pos[0]) + ', ' + Math.round(msg.pos[1]) + ', ' + Math.round(msg.pos[2]) + ')  Slope ' + Number(msg.slopeDeg || 0).toFixed(1) + ' deg';
            updateFooter();
          } else {
            st.sculptCursorPos = null;
          }
          if (msg.changed) scheduleGpuDraw();
          if (st.queuedHoverXY && !st.pointerDown) {
            var tqh = st.queuedHoverXY;
            st.queuedHoverXY = null;
            dispatchHoverPick(tqh[0], tqh[1]);
          } else {
            st.queuedHoverXY = null;
          }
          return;
        }

        if (msg.op === 'down' && msg.reqSeq === st.pickSeq) {
          st.terrainPickPending = false;
          if (!st.pointerDown) return;
          if (msg.hit && Array.isArray(msg.pos)) {
            if (st.turntable) setTurntable(false);
            st.terrainSculpting = true;
            st.dragging = false;
            if (msg.terrainId) st.sculptOpts.terrainId = msg.terrainId;
            st.sculptCursorPos = [Number(msg.pos[0]), Number(msg.pos[1]), Number(msg.pos[2])];
            st.sculptStartXY = [Number(msg.pos[0]), Number(msg.pos[1])];
            st.sculptLastXY = [Number(msg.pos[0]), Number(msg.pos[1])];
            if (st.sculptOpts.op !== 'ramp_grade') {
              sendSculptStroke(st.sculptLastXY, st.sculptLastXY, false);
            } else {
              scheduleGpuDraw();
            }
          } else {
            st.terrainSculpting = false;
            st.dragging = true;
            st.dragPan = false;
            st.lastX = st.latestX;
            st.lastY = st.latestY;
            applyCameraDragDelta(st.latestX - st.downX, st.latestY - st.downY, false);
          }
          return;
        }

        if (msg.op === 'move') {
          st.terrainInFlight = false;
          if (st.terrainSculpting && msg.hit && Array.isArray(msg.pos)) {
            st.sculptCursorPos = [Number(msg.pos[0]), Number(msg.pos[1]), Number(msg.pos[2])];
            st.sculptLastXY = [Number(msg.pos[0]), Number(msg.pos[1])];
            if (st.sculptOpts.op === 'ramp_grade') {
              scheduleGpuDraw();
            } else {
              sendSculptStroke(st.sculptLastXY, st.sculptLastXY, false);
            }
          }
          if (st.queuedTerrainXY && st.terrainSculpting) {
            var tqm = st.queuedTerrainXY;
            st.queuedTerrainXY = null;
            dispatchTerrainMove(tqm[0], tqm[1]);
          } else {
            st.queuedTerrainXY = null;
          }
          return;
        }
        return;
      }

      if (msg.kind === 'gizmoListResult') {
        st.gizmos = Array.isArray(msg.gizmos) ? msg.gizmos : [];
        if (typeof msg.selected === 'number' && msg.selected >= 0 && msg.selected < st.gizmos.length) {
          st.activeGizmo = st.gizmos[msg.selected];
        } else if (!st.gizmoDragging) {
          st.activeGizmo = null;
        }
        updateFooter();
        if (gizmosVisible()) scheduleGpuDraw();
        return;
      }

      if (msg.kind === 'viewportGizmoPicked') {
        if (msg.op === 'hover') {
          st.hoverInFlight = false;
          if (!st.pointerDown && !st.gizmoDragging) {
            st.activeHandle = msg.hit ? (msg.handle || 'none') : 'none';
            if (msg.gizmo) st.activeGizmo = msg.gizmo;
            syncCursor();
            updateFooter();
            if (msg.changed) scheduleGpuDraw();
          }
          if (st.queuedHoverXY && !st.pointerDown && !st.gizmoDragging) {
            var qh = st.queuedHoverXY;
            st.queuedHoverXY = null;
            dispatchHoverPick(qh[0], qh[1]);
          } else {
            st.queuedHoverXY = null;
          }
          return;
        }

        if (msg.op === 'down' && msg.reqSeq === st.pickSeq) {
          st.pickPending = false;
          if (!st.pointerDown) {
            if (msg.hit) {
              st.activeGizmo = msg.gizmo || st.activeGizmo;
              postHost({ cmd: 'viewportGizmoCancel' });
              updateFooter();
              scheduleGpuDraw();
            }
            return;
          }
          if (msg.hit) {
            if (st.turntable) setTurntable(false);
            st.gizmoDragging = true;
            st.dragging = false;
            st.activeHandle = msg.handle || 'none';
            if (msg.gizmo) st.activeGizmo = msg.gizmo;
            syncCursor();
            updateFooter();
            scheduleGpuDraw();
            if (st.latestX !== st.downX || st.latestY !== st.downY) {
              dispatchGizmoDrag(st.latestX, st.latestY);
            }
          } else {
            st.gizmoDragging = false;
            st.dragging = true;
            st.dragPan = false;
            st.lastX = st.latestX;
            st.lastY = st.latestY;
            applyCameraDragDelta(st.latestX - st.downX, st.latestY - st.downY, false);
          }
        }
        return;
      }

      if (msg.kind === 'viewportGizmoDragged') {
        st.dragInFlight = false;
        if (msg.gizmo) {
          st.activeGizmo = msg.gizmo;
          updateFooter();
        }
        scheduleGpuDraw();
        if (st.queuedDragXY && st.gizmoDragging) {
          var qd = st.queuedDragXY;
          st.queuedDragXY = null;
          dispatchGizmoDrag(qd[0], qd[1]);
        } else {
          st.queuedDragXY = null;
        }
        return;
      }

      if (msg.kind === 'gizmoApplied' || msg.kind === 'viewportGizmoCancelled') {
        if (msg.gizmo) st.activeGizmo = msg.gizmo;
        syncCursor();
        updateFooter();
        invalidateScene(false);
        return;
      }

      if (msg.kind === 'undoRedoResult' && msg.ok) {
        invalidateScene(false);
      }
    }

    function bindEvents() {
      if (!canvas) return;

      canvas.addEventListener('pointerdown', function (e) {
        var wantPan = (e.button === 1 || e.button === 2 || e.shiftKey);
        st.pointerDown = true;
        st.pointerId = e.pointerId;
        st.downX = e.clientX;
        st.downY = e.clientY;
        st.latestX = e.clientX;
        st.latestY = e.clientY;
        st.worldClickCandidateId = '';
        try { canvas.setPointerCapture(e.pointerId); } catch (err) {}

        if (!wantPan && e.button === 0 && st.worldActive && st.camView !== 'walk') {
          if (st.worldTool === 'terrainSculpt') {
            if (sendTerrainRay('viewportTerrainPick', 'down', e.clientX, e.clientY)) {
              st.terrainPickPending = true;
              st.dragging = false;
              st.terrainSculpting = false;
              return;
            }
          } else if (sendWorldPick('down', e.clientX, e.clientY)) {
            st.worldPickPending = true;
            st.dragging = false;
            st.worldFaceDragging = false;
            return;
          }
        }

        if (!wantPan && e.button === 0 && gizmosVisible() && sendGizmoPick('down', e.clientX, e.clientY)) {
          st.pickPending = true;
          st.dragging = false;
          st.gizmoDragging = false;
          return;
        }

        st.pickPending = false;
        st.worldPickPending = false;
        st.terrainPickPending = false;
        st.gizmoDragging = false;
        st.worldFaceDragging = false;
        st.terrainSculpting = false;
        st.dragging = true;
        st.dragPan = wantPan;
        st.lastX = e.clientX;
        st.lastY = e.clientY;
      });

      canvas.addEventListener('pointermove', function (e) {
        st.latestX = e.clientX;
        st.latestY = e.clientY;
        if (st.pickPending || st.worldPickPending || st.terrainPickPending) {
          return;
        }
        if (st.terrainSculpting) {
          dispatchTerrainMove(e.clientX, e.clientY);
          return;
        }
        if (st.worldFaceDragging) {
          dispatchWorldFaceDrag(e.clientX, e.clientY);
          return;
        }
        if (st.gizmoDragging) {
          dispatchGizmoDrag(e.clientX, e.clientY);
          return;
        }
        if (!st.dragging) {
          if (st.worldActive || gizmosVisible()) dispatchHoverPick(e.clientX, e.clientY);
          return;
        }
        var dx = e.clientX - st.lastX;
        var dy = e.clientY - st.lastY;
        st.lastX = e.clientX;
        st.lastY = e.clientY;
        applyCameraDragDelta(dx, dy, st.dragPan);
      });

      function endDrag(e, cancelled) {
        var wasGizmoDrag = st.gizmoDragging;
        var wasWorldDrag = st.worldFaceDragging;
        var wasSculpt = st.terrainSculpting;
        var movedPx = e ? (Math.abs(e.clientX - st.downX) + Math.abs(e.clientY - st.downY)) : 999;
        st.pointerDown = false;
        st.pickPending = false;
        st.worldPickPending = false;
        st.terrainPickPending = false;
        st.queuedDragXY = null;
        st.queuedTerrainXY = null;
        if (st.dragging) st.dragging = false;

        if (st.terrainSculpting) {
          st.terrainSculpting = false;
          syncCursor();
          if (!cancelled) {
            var startPt = (st.sculptOpts.op === 'ramp_grade') ? st.sculptStartXY : st.sculptLastXY;
            sendSculptStroke(startPt, st.sculptLastXY, true);
          }
          sendTerrainRay('viewportTerrainHover', 'up', st.latestX, st.latestY);
        } else if (st.worldFaceDragging) {
          st.worldFaceDragging = false;
          syncCursor();
          if (cancelled) {
            postHost({ cmd: 'viewportWorldCancel' });
          } else if (st.worldDragMoved && Math.abs(st.worldDragDelta) > 0.01) {
            postHost({
              cmd: 'worldeditMutate',
              roomName: st.worldRoomName,
              navHull: st.worldNavHull,
              op: {
                op: 'extrude_face',
                id: st.worldDragItemId,
                face: st.worldDragFace,
                delta: st.worldDragDelta,
                grid: st.worldGridSnap
              }
            });
          } else {
            postHost({ cmd: 'viewportWorldCancel' });
          }
        } else if (st.gizmoDragging) {
          st.gizmoDragging = false;
          syncCursor();
          if (cancelled) {
            postHost({ cmd: 'viewportGizmoCancel' });
          } else {
            if (e && (e.clientX !== st.downX || e.clientY !== st.downY)) {
              var pt = canvasLocalXY(e.clientX, e.clientY);
              postHost({ cmd: 'viewportGizmoDrag', cam: cameraPayload(), w: pt.w, h: pt.h, x: pt.x, y: pt.y });
            }
            postHost({ cmd: 'viewportGizmoCommit', asset: st.targetAsset || '' });
          }
        } else if (!cancelled && st.worldActive && st.worldClickCandidateId && movedPx < 5 && e) {
          sendWorldPick('select', e.clientX, e.clientY);
        }

        if (wasGizmoDrag || wasWorldDrag || wasSculpt || e) {
          try { if (e) canvas.releasePointerCapture(e.pointerId); } catch (err) {}
        }
      }

      canvas.addEventListener('pointerup', function (e) { endDrag(e, false); });
      canvas.addEventListener('pointercancel', function (e) { endDrag(e, true); });
      canvas.addEventListener('pointerleave', function () {
        if (!st.pointerDown && !st.gizmoDragging && !st.worldFaceDragging) {
          if (st.activeHandle !== 'none' || st.worldHoverFace !== 'none' || st.sculptCursorPos) {
            st.activeHandle = 'none';
            st.worldHoverFace = 'none';
            st.sculptCursorPos = null;
            syncCursor();
            scheduleGpuDraw();
          }
        }
      });

      window.addEventListener('keydown', function (e) {
        if (e.key === 'Escape' && (st.gizmoDragging || st.worldFaceDragging || st.terrainSculpting)) {
          e.preventDefault();
          endDrag(null, true);
          return;
        }
        if (st.camView !== 'walk' || e.ctrlKey || e.metaKey || e.altKey || isEditableTarget(e.target)) return;
        var k = String(e.key || '').toLowerCase();
        var hit = true;
        if (k === 'w' || k === 'arrowup') st.walkKeys.w = true;
        else if (k === 's' || k === 'arrowdown') st.walkKeys.s = true;
        else if (k === 'a' || k === 'arrowleft') st.walkKeys.a = true;
        else if (k === 'd' || k === 'arrowright') st.walkKeys.d = true;
        else if (k === 'shift') st.walkKeys.shift = true;
        else hit = false;
        if (hit) {
          if (k.indexOf('arrow') === 0) e.preventDefault();
          ensureWalkLoop();
        }
      });

      window.addEventListener('keyup', function (e) {
        var k = String(e.key || '').toLowerCase();
        if (k === 'w' || k === 'arrowup') st.walkKeys.w = false;
        else if (k === 's' || k === 'arrowdown') st.walkKeys.s = false;
        else if (k === 'a' || k === 'arrowleft') st.walkKeys.a = false;
        else if (k === 'd' || k === 'arrowright') st.walkKeys.d = false;
        else if (k === 'shift') st.walkKeys.shift = false;
      });

      canvas.addEventListener('wheel', function (e) {
        e.preventDefault();
        if (st.camView === 'walk') {
          var step = e.deltaY < 0 ? 48.0 : -48.0;
          requestWalkStep(step, 0.0);
          return;
        }
        var factor = e.deltaY > 0 ? 1.10 : 0.90;
        var maxDist = st.worldActive ? 8000.0 : 1600.0;
        st.dist = Math.max(18.0, Math.min(maxDist, st.dist * factor));
        updateFooter();
        scheduleGpuDraw();
      }, { passive: false });

      var passSel = byId('viewportPassSelect');
      if (passSel) {
        passSel.addEventListener('change', function () {
          setDebugMode(parseInt(passSel.value, 10));
        });
      }
      var camSel = byId('viewportCameraSelect');
      if (camSel) {
        camSel.addEventListener('change', function () { setCameraPreset(camSel.value); });
      }

      var tabstrip = byId('domainTabstrip');
      if (tabstrip) {
        tabstrip.addEventListener('click', function (e) {
          var tab = e.target && e.target.closest ? e.target.closest('[data-domain]') : null;
          if (!tab) return;
          var dom = tab.getAttribute('data-domain');
          if (dom === 'world') {
            activateWorldCameraFrame(true);
            postHost({ cmd: 'viewportSetWorldActive', active: true });
            invalidateScene(false);
          } else if (st.worldActive) {
            activateWorldCameraFrame(false);
            postHost({ cmd: 'viewportSetWorldActive', active: false });
            invalidateScene(true);
          }
        });
      }

      var overlayBtns = { btnVpGrid: 'grid', btnVpBounds: 'bounds', btnVpWire: 'wire', btnVpSockets: 'sockets' };
      Object.keys(overlayBtns).forEach(function (id) {
        var b = byId(id);
        if (b) b.addEventListener('click', function () { toggleOverlay(overlayBtns[id]); syncOverlayUi(); });
      });

      var ovBtn = byId('btnVpOverlays');
      var ovMenu = byId('vpOverlayMenu');
      if (ovBtn && ovMenu) {
        ovBtn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          var open = ovMenu.hidden;
          ovMenu.hidden = !open;
          ovBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
          if (open) syncOverlayUi();
        });
        ovMenu.addEventListener('click', function (ev) { ev.stopPropagation(); });
        document.addEventListener('click', function () {
          if (!ovMenu.hidden) { ovMenu.hidden = true; ovBtn.setAttribute('aria-expanded', 'false'); }
        });
        var bindOv = function (id, fn) { var el = byId(id); if (el) el.addEventListener('change', fn); };
        bindOv('ovChkGrid',    function () { toggleOverlay('grid'); syncOverlayUi(); });
        bindOv('ovChkBounds',  function () { toggleOverlay('bounds'); syncOverlayUi(); });
        bindOv('ovChkWire',    function () { toggleOverlay('wire'); syncOverlayUi(); });
        bindOv('ovChkSockets', function () { toggleOverlay('sockets'); syncOverlayUi(); });
        bindOv('ovChkHits',    function (ev) {
          setDebugMode(ev.target.checked ? 9 : 0);
          var ps = byId('viewportPassSelect');
          if (ps) ps.value = String(ev.target.checked ? 9 : 0);
          syncOverlayUi();
        });
      }
      var clearOv = function () { setComposerOverlay('none', null); };
      var clrBtn = byId('btnVpClearOverlay');
      if (clrBtn) clrBtn.addEventListener('click', clearOv);
      var ovPill = byId('vpActiveOverlayPill');
      if (ovPill) ovPill.addEventListener('click', clearOv);

      var resetBtn = byId('btnResetCamera');
      if (resetBtn) resetBtn.addEventListener('click', resetCamera);

      var turnBtn = byId('btnTurntable');
      if (turnBtn) {
        turnBtn.addEventListener('click', function () {
          toggleTurntable();
        });
      }

      if (window.chrome && window.chrome.webview) {
        window.chrome.webview.addEventListener('message', function (ev) {
          onHostMessage(ev.data);
        });
      }

      /* Re-render GPU backdrop immediately on Dark <-> Light theme toggle (0 HTTP fetches) */
      if (typeof MutationObserver !== 'undefined' && document.documentElement) {
        new MutationObserver(function () {
          if (st.sceneLoaded) scheduleGpuDraw();
        }).observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
      }

      var stage = byId('viewportStageWrap');
      if (stage && typeof ResizeObserver !== 'undefined') {
        var resizeTimer = 0;
        new ResizeObserver(function () {
          clearTimeout(resizeTimer);
          resizeTimer = setTimeout(function () { scheduleGpuDraw(); }, 24);
        }).observe(stage);
      } else {
        window.addEventListener('resize', function () { scheduleGpuDraw(); });
      }
    }

    function getStats() {
      return {
        backend: st.backend,
        renderer: glRenderer,
        softwareRenderer: isSoftwareGl,
        framesRendered: st.framesRendered,
        lastFrameMs: st.lastFrameMs,
        rgbaFetchCount: st.rgbaFetchCount,
        sceneFetchCount: st.sceneFetchCount,
        debugMode: st.debugMode,
        passName: PASS_NAMES[st.debugMode] || 'Lit PBR',
        camView: st.camView,
        overlays: { grid: st.overlays.grid, bounds: st.overlays.bounds, wire: st.overlays.wire, sockets: st.overlays.sockets },
        source: st.lastSource,
        statusLabel: st.statusLabel,
        hasSubject: st.hasSubject,
        tris: st.lastTris,
        surfaces: st.lastSurfaces,
        nonBlank: st.lastNonBlank,
        checksum: st.lastChecksum,
        turntable: st.turntable,
        previewFrame: st.previewFrame,
        previewTotalFrames: st.previewTotalFrames,
        activeGizmo: st.activeGizmo,
        gizmoCount: st.gizmos.length,
        worldActive: st.worldActive,
        worldTool: st.worldTool,
        worldRoomName: st.worldRoomName,
        worldSelectedId: st.worldSelectedId,
        walkEye: st.walkEye.slice(),
        composerDomain: st.composerDomain
      };
    }

    bindEvents();
    updateFooter();

    var api = {
      requestFrame: requestFrame,
      invalidateScene: invalidateScene,
      orbitDelta: orbitDelta,
      setDebugMode: setDebugMode,
      setCameraView: setCameraView,
      setCameraPreset: setCameraPreset,
      setOverlay: setOverlay,
      toggleOverlay: toggleOverlay,
      toggleTurntable: toggleTurntable,
      setTurntable: setTurntable,
      resetCamera: resetCamera,
      setTargetAsset: setTargetAsset,
      setSplitPreview: setSplitPreview,
      setPreviewFrame: setPreviewFrame,
      listGizmos: listGizmos,
      setWorldActive: setWorldActive,
      setWorldTool: setWorldTool,
      setWorldScene: setWorldScene,
      setComposerOverlay: setComposerOverlay,
      setScaleRefs: setScaleRefs,
      getStats: getStats
    };
    activeInstance = api;
    if (typeof window !== 'undefined') {
      window.DoomforgeViewport = api;
    }
    return api;
  }

  return {
    create: create,
    PASS_NAMES: PASS_NAMES,
    CAMERA_PRESETS: CAMERA_PRESETS,
    setPreviewFrame: function (frame, totalFrames, animPath) {
      return activeInstance ? activeInstance.setPreviewFrame(frame, totalFrames, animPath) : Promise.resolve(null);
    },
    setWorldTool: function (mode, opts) {
      return activeInstance ? activeInstance.setWorldTool(mode, opts) : Promise.resolve(null);
    },
    setWorldScene: function (previewObj) {
      return activeInstance ? activeInstance.setWorldScene(previewObj) : Promise.resolve(null);
    },
    setComposerOverlay: function (domain, previewObj) {
      return activeInstance ? activeInstance.setComposerOverlay(domain, previewObj) : Promise.resolve(null);
    },
    setScaleRefs: function (flags) {
      return activeInstance ? activeInstance.setScaleRefs(flags) : Promise.resolve(null);
    },
    setCameraPreset: function (preset) {
      return activeInstance ? activeInstance.setCameraPreset(preset) : Promise.resolve(null);
    }
  };
})();
