/* ide_code_intel.js -- Phase 8 Zero-Cursor-Lag Viewport-Virtualized Smart Code / Decl /
 * Lua / Map / FGA / JSON Editor & WebView2 Intelligence Engine for Doomforge.
 *
 * Capabilities:
 *   1. Strict metric-locked transparent-textarea overlay (Consolas 12.5px, line-height 19px,
 *      synchronous scrollTop/scrollLeft mirror, < 1.5 ms keystroke budget on 15,000+ line files,
 *      rendering ONLY visible lines [firstVis - 20 .. lastVis + 20]).
 *   2. Incremental per-line state-machine lexers for .decl (Rule-46 + 45 archetypes + 263 decl
 *      folders + custom grammars), .lua (Lua 5.4, api=1, on.* hooks, 28 engine namespaces,
 *      18 SDK kits including playable/frontier, -- @df:node <id>, multiline strings/comments),
 *      .map (Valve-220 / brushDef3), .fga (3D vector fields), and .json.
 *   3. 4-Slot Interactive 56px Flush Gutter (border-radius: 0):
 *      - Slot A: F9 Lua DAP breakpoint dot + #icon-triangle-alert / #icon-circle-info / #icon-sparkles
 *      - Slot B: tabular-nums physical canonical line numbers
 *      - Slot C: clickable -- @df:node <id> visual-node jump badge
 *      - Slot D: collapsible { ... } / [ ... ] / function..end block fold chevrons
 *   4. Non-Destructive FoldProjection Invariant: getCanonicalText() unconditionally expands all
 *      folded spans before saveFile, Verify, cstSetKey, search, or undo commit.
 *   5. Bracket, Brace & Lua Keyword-Block Matcher (.ci-match-box).
 *   6. Context-Aware Autocomplete (Ctrl+Space & live triggers . : { " /), 280px detail flyout,
 *      Co-op Realm pills (SERVER / CLIENT / SHARED / CHEATKEEP), Signature Help (#ciSigHelp),
 *      Pointer Dwell Hover Cards (#ciHoverCard), Dual-Tier Wavy Squiggles, Ctrl+. Quick-Fixes,
 *      and Ctrl+Click / F12 Go-to-Definition with Alt+Left / Alt+Right history & Stock Inspector.
 * Pure 7-bit ASCII. Zero emojis.
 */
window.DoomforgeCodeIntel = (function () {
  'use strict';

  var LINE_H = 19;
  var PAD_TOP = 10;
  var PAD_LEFT = 14;
  var GUTTER_W = 56;
  var OVERSCAN = 20;

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function iconSvg(name) {
    return '<svg class="ui-icon" aria-hidden="true"><use href="#icon-' + name + '"></use></svg>';
  }

  function toneIcon(name, tone) {
    return '<span class="df-ticon ci-ac-icon tone-' + (tone || 'muted') + '">' + iconSvg(name) + '</span>';
  }

  function isIdentStart(cc) {
    return (cc >= 65 && cc <= 90) || (cc >= 97 && cc <= 122) || cc === 95;
  }

  function isIdentChar(cc) {
    return isIdentStart(cc) || (cc >= 48 && cc <= 57);
  }

  function isDigit(cc) {
    return cc >= 48 && cc <= 57;
  }

  function isHexDigit(cc) {
    return isDigit(cc) || (cc >= 65 && cc <= 70) || (cc >= 97 && cc <= 102);
  }

  function levenshtein(a, b) {
    if (a === b) return 0;
    var la = a.length, lb = b.length;
    if (Math.abs(la - lb) > 2) return 3;
    if (!la) return lb;
    if (!lb) return la;
    var prev = new Array(lb + 1);
    var curr = new Array(lb + 1);
    for (var j = 0; j <= lb; j++) prev[j] = j;
    for (var i = 1; i <= la; i++) {
      curr[0] = i;
      var rowMin = curr[0];
      var ca = a.charCodeAt(i - 1);
      for (var k = 1; k <= lb; k++) {
        var cost = (ca === b.charCodeAt(k - 1)) ? 0 : 1;
        var v = Math.min(prev[k] + 1, curr[k - 1] + 1, prev[k - 1] + cost);
        curr[k] = v;
        if (v < rowMin) rowMin = v;
      }
      if (rowMin > 2) return 3;
      var tmp = prev; prev = curr; curr = tmp;
    }
    return prev[lb];
  }

  function fuzzyScore(query, candidate) {
    if (!query) return 100;
    var q = query.toLowerCase();
    var c = candidate.toLowerCase();
    if (c === q) return 1000;
    if (c.indexOf(q) === 0) return 850 - Math.min(120, c.length - q.length);
    var segIdx = c.indexOf('/' + q);
    if (segIdx < 0) segIdx = c.indexOf('_' + q);
    if (segIdx >= 0) return 720 - Math.min(100, segIdx);
    var subIdx = c.indexOf(q);
    if (subIdx >= 0) return 600 - Math.min(120, subIdx);
    var qi = 0, score = 200, streak = 0;
    for (var ci = 0; ci < c.length && qi < q.length; ci++) {
      if (c.charCodeAt(ci) === q.charCodeAt(qi)) {
        qi++;
        streak++;
        score += 12 + streak * 6;
      } else {
        streak = 0;
      }
    }
    return qi === q.length ? score : -1;
  }

  /* -------------------------------------------------------------------------
   * Dynamic Schema Store (Hydrated from C++ codeIntelBootstrapResult)
   * ------------------------------------------------------------------------- */
  var ARCHETYPES = [];
  var ARCHETYPE_MAP = Object.create(null);

  var RENDER_PARMS = [
    { name: 'color', kind: 'Vec4', defVal: '{ 1, 1, 1, 1 }' },
    { name: 'color2', kind: 'Vec4', defVal: '{ 1, 1, 1, 1 }' },
    { name: 'virtualmapping', kind: 'Vec4', defVal: '{ 0, 0, 0, 0 }' },
    { name: 'usevirtualmapping', kind: 'Vec4', defVal: '{ 1, 0, 0, 0 }' },
    { name: 'ramp1', kind: 'Vec4', defVal: '{ 0, 1, 0, 0 }' },
    { name: 'ramp2', kind: 'Vec4', defVal: '{ 0, 1, 0, 0 }' },
    { name: 'bloommaskscale', kind: 'Vec4', defVal: '{ 1, 1, 1, 1 }' },
    { name: 'bloomcolor', kind: 'Vec4', defVal: '{ 1.0, 1.0, 1.0, 1.0 }' },
    { name: 'emissive', kind: 'Vec4', defVal: '{ 1, 1, 1, 1 }' },
    { name: 'custompatternalbedo0', kind: 'Vec4', defVal: '{ 1, 1, 1, 1 }' },
    { name: 'custompatternalbedo1', kind: 'Vec4', defVal: '{ 1, 1, 1, 1 }' },
    { name: 'custompattern2albedo0', kind: 'Vec4', defVal: '{ 1, 1, 1, 1 }' },
    { name: 'custombloomalbedo', kind: 'Vec4', defVal: '{ 1, 1, 1, 1 }' },
    { name: 'customprimaryalbedo', kind: 'Vec4', defVal: '{ 1, 1, 1, 1 }' },
    { name: 'customsecondaryalbedo', kind: 'Vec4', defVal: '{ 1, 1, 1, 1 }' },
    { name: 'tiling', kind: 'Vec4', defVal: '{ 1, 1, 0, 0 }' },
    { name: 'uvscale', kind: 'Vec4', defVal: '{ 1, 1, 1, 1 }' },
    { name: 'uvoffset', kind: 'Vec4', defVal: '{ 1, 1, 1, 1 }' },
    { name: 'alphascale', kind: 'Vec4', defVal: '{ 1, 1, 1, 1 }' },
    { name: 'alphatest', kind: 'Vec4', defVal: '{ 1, 1, 1, 1 }' },
    { name: 'albedomap', kind: 'Tex2D', defVal: 'textures/system/constant_color/white' },
    { name: 'normalmap', kind: 'Tex2D', defVal: 'textures/system/constant_color/white' },
    { name: 'specularmap', kind: 'Tex2D', defVal: 'textures/system/constant_color/white' },
    { name: 'smoothnessmap', kind: 'Tex2D', defVal: 'textures/system/constant_color/white' }
  ];
  var RENDER_PARM_MAP = Object.create(null);
  (function initDefaultRenderParmMap() {
    for (var i = 0; i < RENDER_PARMS.length; i++) {
      RENDER_PARM_MAP[RENDER_PARMS[i].name.toLowerCase()] = RENDER_PARMS[i];
    }
  })();

  function hydrateRenderParms(rawList) {
    if (!Array.isArray(rawList) || !rawList.length) return;
    RENDER_PARMS.length = 0;
    RENDER_PARM_MAP = Object.create(null);
    for (var i = 0; i < rawList.length; i++) {
      var rp = rawList[i];
      if (!rp || !rp.name) continue;
      var entry = {
        name: String(rp.name),
        kind: String(rp.kind || 'Vec4'),
        defVal: String(rp.defVal != null ? rp.defVal : '{ 0, 0, 0, 0 }')
      };
      var low = entry.name.toLowerCase();
      if (!RENDER_PARM_MAP[low]) {
        RENDER_PARM_MAP[low] = entry;
        RENDER_PARMS.push(entry);
      }
    }
  }

  function isPlayCrashDiag(d) {
    if (!d) return false;
    var c = String(d.code || '');
    if (c === 'CI_DECL_LIST_SPARSE_HOLE' || c === 'CI_DECL_NULL_RENDERPARM') return true;
    return /^Play crash:/i.test(String(d.message || ''));
  }

  function stripPlayCrashPrefix(msg) {
    return String(msg || '').replace(/^Play crash:\s*/i, '');
  }

  function hydrateArchetypes(rawList) {
    ARCHETYPES.length = 0;
    ARCHETYPE_MAP = Object.create(null);
    if (!Array.isArray(rawList)) return;
    for (var i = 0; i < rawList.length; i++) {
      var ra = rawList[i];
      if (!ra || !ra.id) continue;
      var entry = {
        id: String(ra.id),
        tier: ra.tier || '',
        group: ra.tier || ra.group || 'Archetype',
        folderHint: ra.folderHint || '',
        loweredClass: ra.loweredClass || '',
        baseDecl: ra.baseDecl || '',
        tone: ra.tone || 'violet',
        icon: ra.icon || 'braces',
        doc: ra.doc || '',
        snippet: ra.snippet || '',
        keys: Array.isArray(ra.keys) ? ra.keys : [],
        subBlocks: Array.isArray(ra.subBlocks) ? ra.subBlocks : []
      };
      ARCHETYPES.push(entry);
      ARCHETYPE_MAP[entry.id] = entry;
    }
    if (ARCHETYPE_MAP.effect && !ARCHETYPE_MAP.fx) {
      ARCHETYPE_MAP.fx = ARCHETYPE_MAP.effect;
    }
  }

  var DECL_KEYWORDS = {
    type: 1, inherit: 1, edit: 1, renderParms: 1, renderProg: 1, viewmodel: 1, mod: 1,
    inputs: 1, outputs: 1, properties: 1, clip: 1, subWeb: 1, state: 1, edge: 1,
    settings: 1, body: 1, constraint: 1, soundShaderParms: 1, animAliases: 1,
    tagData: 1, channelGroup: 1, class: 1, expandInheritance: 1, networkReplicated: 1
  };

  var DECL_SUB_NS = {
    light: 1, decal: 1, shake: 1, flash: 1, screen: 1, blur: 1, focus: 1, flare: 1,
    trail: 1, model: 1, sound: 1, glow: 1, environment: 1, wind: 1, particles: 1,
    pulse: 1, flicker: 1, fade: 1, curve: 1, stageprogram: 1
  };

  var DECL_FOLDER_FIELDS = {
    weapon: ['weaponDecl', 'handsModelMD6', 'thirdPersonMD6', 'fireParms', 'ammoParms', 'spreadParms', 'recoilParms', 'ironSightParms', 'damageDecl', 'projectileDecl', 'fireRate', 'clipSize'],
    projectile: ['speed', 'gravity', 'fuseMs', 'maxBounces', 'restitution', 'splashRadius', 'damageParms', 'damageDecl', 'detonateEffect', 'trailEffect', 'collisionMask'],
    damage: ['baseDamage', 'maxDamage', 'minDamage', 'radius', 'knockback', 'goreLevel', 'painType', 'statusEffectDecl', 'armorPenetration'],
    statuseffect: ['cppClass', 'durationMs', 'stackLimit', 'refreshOnReapply', 'damageMultiplier', 'speedMultiplier', 'incomingDamageScale', 'restrictedEffects', 'screenFxDecl', 'runningOutLeadMs'],
    perks: ['slotCategory', 'doubleJumpZ', 'airControlScale', 'ledgeGrabSpeedScale', 'gloryKillRangeScale', 'equipmentCooldownScale', 'inFlightMobility'],
    lootdrop: ['dropCountMin', 'dropCountMax', 'ejectionConeDeg', 'ejectionSpeed', 'entries', 'ammoCategory'],
    botdef: ['callsign', 'skillDecl', 'behaviorTree', 'accuracy', 'reactionMs', 'leashDistUnits', 'primaryWeaponDecl', 'customizedArmor'],
    codex: ['codexId', 'category', 'title', 'headerImage', 'pages'],
    soundenv: ['decayTimeSec', 'earlyReflectionsDb', 'lateReverbDb', 'hfDamping', 'diffusion'],
    gorewounds: ['joint', 'radius', 'offset', 'hideSubmesh', 'showSubmesh', 'woundEffect', 'usewoundclip'],
    syncinteractions: ['syncCameraJoint', 'approachAngleMin', 'approachAngleMax', 'triggerDist', 'woundOpenFrame', 'playerReleaseFrame', 'chainsawFuelCost']
  };

  var STATUS_EFFECT_CLASSES = [
    'idStatusEffect', 'idStatusEffect_Augmented', 'idStatusEffect_Berserk', 'idStatusEffect_Burn',
    'idStatusEffect_DamageMultiplier', 'idStatusEffect_DirectionalDamageIndicator', 'idStatusEffect_Freeze',
    'idStatusEffect_Generic', 'idStatusEffect_Haste', 'idStatusEffect_HealthDegeneration',
    'idStatusEffect_HealthRegeneration', 'idStatusEffect_Invisibility', 'idStatusEffect_Invulnerable',
    'idStatusEffect_MovementModifier', 'idStatusEffect_Onslaught', 'idStatusEffect_ScreenEffect',
    'idStatusEffect_SlowTime', 'idStatusEffect_Taunt'
  ];

  var COMMON_ENUMS = [
    'MONSTER_TYPE_FODDER', 'MONSTER_TYPE_HEAVY', 'MONSTER_TYPE_SUPER_HEAVY', 'MONSTER_TYPE_AMBIENT', 'MONSTER_TYPE_BOSS',
    'CLIPMODEL_BOX', 'CLIPMODEL_CYLINDER', 'CLIPMODEL_CAPSULE', 'CLIPMODEL_SPHERE',
    'WEAPONANIM_RIFLE', 'WEAPONANIM_SHOTGUN', 'WEAPONANIM_HEAVY', 'WEAPONANIM_PISTOL', 'WEAPONANIM_CHAINSAW', 'WEAPONANIM_BFG',
    'FX_PARTICLE', 'FX_RIBBON', 'FX_LIGHT', 'FX_DECAL', 'FX_SOUND', 'FX_MODEL', 'FX_FLARE'
  ];

  var DEFAULT_RIG_JOINTS = [
    { label: 'origin', detail: 'joint #0 (root)', doc: 'Root motion ground plane bone.' },
    { label: 'pelvis', detail: 'joint #1 (origin)', doc: 'Center-of-mass pelvis joint.' },
    { label: 'spine_01', detail: 'joint #2 (pelvis)', doc: 'Lower torso spine bone.' },
    { label: 'spine_03', detail: 'joint #4 (spine_02)', doc: 'Upper chest torso attachment bone.' },
    { label: 'head', detail: 'joint #12 (neck)', doc: 'Head look-at and critical headshot bone.' },
    { label: 'righthandattach', detail: 'socket (r_hand)', doc: '1P/3P right-hand weapon grip attachment joint.' },
    { label: 'lefthand_ik', detail: 'socket (l_hand)', doc: '1P foregrip IK target joint.' },
    { label: 'syncCameraJoint', detail: 'camera bone', doc: '1P Glory-Kill / Chainsaw sync camera trajectory bone.' },
    { label: 'tag_muzzle', detail: 'authored tag', doc: 'Primary weapon or demon projectile launch socket.' },
    { label: 'tag_muzzle_l', detail: 'authored tag', doc: 'Left turret/cannon barrel muzzle socket.' },
    { label: 'tag_muzzle_r', detail: 'authored tag', doc: 'Right turret/cannon barrel muzzle socket.' },
    { label: 'tag_brass', detail: 'authored tag', doc: 'Shell casing ejection socket.' },
    { label: 'tag_cockpit', detail: 'authored tag', doc: '1P vehicle cockpit camera anchor tag.' },
    { label: 'ci_editor_prop_0', detail: 'carrier tag', doc: 'Pose-baked SnapMap Editor preview companion tag.' }
  ];

  var STOCK_ASSET_FALLBACKS = [
    'generated/decls/entitydef/ai/demon/imp.decl',
    'generated/decls/entitydef/ai/demon/hellknight.decl',
    'generated/decls/entitydef/ai/demon/baron.decl',
    'generated/decls/entitydef/weapon/player/plasma_rifle.decl',
    'generated/decls/entitydef/weapon/player/super_shotgun.decl',
    'generated/decls/material2/models/monsters/imp/imp_body.decl',
    'generated/decls/fx/weapons/plasma_rifle/muzzle_flash.decl',
    'models/monsters/imp/imp.bmd6model',
    'models/characters/male_hero/mp/mp.md6skl',
    'models/weapons/plasma_rifle/plasma_rifle.bmd6model',
    'ammo/player/coop/loadout/plasma_rifle_mp_base',
    'ammo/player/coop/loadout/combat_shotgun_mp_base',
    'ammo/player/coop/loadout/heavy_assault_rifle_mp_base',
    'textures/uac/wall_panel',
    'editor/blocking_materials'
  ];

  var LUA_KEYWORDS = {
    'local': 1, 'function': 1, 'return': 1, 'if': 1, 'then': 1, 'elseif': 1, 'else': 1,
    'for': 1, 'in': 1, 'while': 1, 'do': 1, 'repeat': 1, 'until': 1, 'end': 1,
    'and': 1, 'or': 1, 'not': 1, 'break': 1, 'goto': 1, 'api': 1
  };

  /* All 28 Engine Namespaces + 18 SDK Kits + Globals */
  var LUA_NAMESPACES = {
    on: 1, entity: 1, player: 1, ai: 1, ui: 1, hud: 1, net: 1, audio: 1, render: 1, world: 1,
    combat: 1, bot: 1, camera: 1, physics: 1, decl: 1, timer: 1, timeline: 1, game: 1,
    snapmap: 1, cmd: 1, node: 1, storage: 1, math3d: 1, fx: 1, sound: 1, light: 1, mover: 1, cvar: 1,
    campaign: 1, enemy: 1, enemy_archetype: 1, enemy_locomotion: 1, enemy_phase: 1,
    enemy_placement: 1, enemy_probe: 1, enemy_snapmap: 1, enemy_status: 1, enemy_target: 1,
    enemy_weapon: 1, weapon: 1, playable: 1, frontier: 1,
    require: 1, first: 1, all: 1, by_name: 1, by_tag: 1, owns: 1, uses: 1
  };

  var CLIENT_ONLY_HOOKS = {
    hud_draw: 1, client_tick: 1, ui_cursor: 1, ui_click: 1, client_init: 1
  };

  var HOOK_PARAM_TYPES = {
    ai_damaged: ['AI', 'Entity', 'DamageView'],
    ai_killed: ['AI', 'Entity'],
    ai_spawn: ['AI'],
    actor_damaged: ['Actor', 'Entity', 'DamageView'],
    actor_killed: ['Actor', 'Entity'],
    player_spawn: ['Player'],
    player_damaged: ['Player', 'Entity', 'DamageView'],
    player_killed: ['Player', 'Entity'],
    player_use: ['Player', 'Entity'],
    weapon_fire: ['Player', 'Weapon'],
    weapon_reload: ['Player', 'Weapon'],
    projectile_hit: ['Projectile', 'Entity'],
    before_loot_drop: ['Actor', 'Player']
  };

  function M(name, sig, realm, ret, doc, params) {
    return { name: name, sig: sig, realm: realm || 'SHARED', ret: ret || 'nil', doc: doc || '', params: params || [] };
  }

  /* Populated strictly from C++ codeIntelBootstrap schema (zero hardcoded phantom APIs). */
  var LUA_API_TABLES = {};
  var HANDLE_METHODS = {};
  var HANDLE_PARENTS = {};

  var MAP_CLASSNAMES = [
    { id: 'worldspawn', doc: 'Root Valve-220 room brushwork and ambient world properties.' },
    { id: 'info_snap_doorway', doc: 'Standard 512x256 SnapMap module portal connection anchor.' },
    { id: 'light', doc: 'Baked + runtime point/spot light entity (6-slice shadow budget aware).' },
    { id: 'ai_traversal_link', doc: 'AAS2 jump, climb, or drop demon navigation link.' },
    { id: 'func_clip_shoot_through', doc: '0x18 railing/grate clip blocking players while passing projectiles.' },
    { id: 'env_area', doc: 'Spatial post-process & fog idDeclEnv AABB transition zone.' },
    { id: 'sound_env_area', doc: 'Spatial convolution reverb idDeclSoundEnv acoustic zone.' }
  ];

  var JSON_SCHEMAS = {
    'mod.json': [
      { key: 'name', detail: 'string', doc: 'Human-readable mod display title.' },
      { key: 'author', detail: 'string', doc: 'Creator display name.' },
      { key: 'version', detail: 'string', doc: 'Semantic version (e.g. "1.0.0").' },
      { key: 'description', detail: 'string', doc: 'Short Workshop & Studio mod summary.' },
      { key: 'snapmap-plus', detail: 'object', doc: 'Snapmap+ format=2 & 8-char lowercase alphanumeric salt block.' },
      { key: 'dependencies', detail: 'array', doc: 'Optional dependent mod IDs.' }
    ],
    'default': [
      { key: 'schema', detail: 'string', doc: 'Doomforge sidecar schema version identifier.' },
      { key: 'name', detail: 'string', doc: 'Asset or studio sidecar slug.' },
      { key: 'mode', detail: 'string', doc: 'Active studio authoring sub-mode.' },
      { key: 'template', detail: 'string', doc: 'Starter template identifier.' }
    ]
  };

  /* -------------------------------------------------------------------------
   * Incremental Per-Line State-Machine Lexers (.decl + 21 DOOM 2016 decl grammars,
   * .lua, .map, .json / .md6rig, .fga)
   * ------------------------------------------------------------------------- */
  var DECL_EXT_RE = /\.(decl|tdef|def|m2|af|aweb|md6def|prt|fx|env|cloth|break|skin|sndshd|vset|ebolt|flare|ribbon|vo|walkik|vmtr|lang)$/;

  function detectLang(relPath, categoryHint, binaryFormatHint) {
    var p = String(relPath || '').toLowerCase();
    if (/\.lua$/.test(p) || categoryHint === 'lua') return 'lua';
    if (/\.map$/.test(p)) return 'map';
    if (/\.fga$/.test(p)) return 'fga';
    if (/\.(json|md6rig)$/.test(p) || categoryHint === 'json') return 'json';
    if (DECL_EXT_RE.test(p) || categoryHint === 'decl' || p.indexOf('stock:') === 0) return 'decl';
    if (binaryFormatHint) return 'decl';
    return 'text';
  }

  function looksLikeAssetString(inner, prevWord) {
    if (!inner) return false;
    if (prevWord === 'require' || prevWord === 'inherit' || prevWord === 'material' ||
        prevWord === 'model' || prevWord === 'mesh' || prevWord === 'sound' ||
        prevWord === 'script' || prevWord === 'fxDecl' || prevWord === 'projectileDecl' ||
        prevWord === 'damageDecl' || prevWord === 'envDecl' || prevWord === 'handsModelMD6' ||
        prevWord === 'thirdPersonMD6' || prevWord === 'albedo' || prevWord === 'normal') {
      return inner.indexOf(' ') === -1;
    }
    if (inner.indexOf(' ') !== -1) return false;
    if (inner.indexOf('/') !== -1 && /^[a-zA-Z0-9_.\-/]+$/.test(inner)) return true;
    return /\.(decl|lua|bimage|bmd6model|bmd6skl|bmd6anim|bmodel|bswf|bk2|bnk|wem|wav|fga|map|json)$/i.test(inner);
  }

  function lexDeclLine(line, inState) {
    var toks = [];
    var n = line.length;
    var i = 0;
    var inBlkCmt = (inState & 1) !== 0;
    var prevIdent = '';
    var firstIdentOnLine = true;

    function push(s, e, cls) { if (e > s) toks.push({ s: s, e: e, cls: cls }); }

    while (i < n) {
      if (inBlkCmt) {
        var endC = line.indexOf('*/', i);
        if (endC === -1) {
          var clsC = line.indexOf('[df-fold:') !== -1 ? 'ci-fold-token' : 'hl-cmt';
          push(i, n, clsC);
          return { tokens: toks, endState: 1 };
        }
        var sub = line.slice(i, endC + 2);
        push(i, endC + 2, sub.indexOf('[df-fold:') !== -1 ? 'ci-fold-token' : 'hl-cmt');
        i = endC + 2;
        inBlkCmt = false;
        continue;
      }

      var cc = line.charCodeAt(i);
      if (cc <= 32) { i++; continue; }

      /* Line or block comment */
      if (cc === 47 && i + 1 < n) {
        var nx = line.charCodeAt(i + 1);
        if (nx === 47) {
          var rest = line.slice(i);
          var isAnnot = /@df:(node|section|state|brush)\b/.test(rest);
          push(i, n, isAnnot ? 'hl-annot' : 'hl-cmt');
          break;
        }
        if (nx === 42) {
          var closeIdx = line.indexOf('*/', i + 2);
          if (closeIdx === -1) {
            push(i, n, 'hl-cmt');
            inBlkCmt = true;
            break;
          }
          var blkTxt = line.slice(i, closeIdx + 2);
          push(i, closeIdx + 2, blkTxt.indexOf('[df-fold:') !== -1 ? 'ci-fold-token' : 'hl-cmt');
          i = closeIdx + 2;
          continue;
        }
      }

      /* Quoted string */
      if (cc === 34) {
        var j = i + 1;
        while (j < n) {
          var sc = line.charCodeAt(j);
          if (sc === 92) { j += 2; continue; }
          if (sc === 34) { j++; break; }
          j++;
        }
        var inner = line.slice(i + 1, j > i + 1 && line.charCodeAt(j - 1) === 34 ? j - 1 : j);
        var isEnum = /^[A-Z][A-Z0-9_]{3,}$/.test(inner);
        var clsS = isEnum ? 'hl-enum' : (looksLikeAssetString(inner, prevIdent) ? 'hl-asset' : 'hl-str');
        push(i, j, clsS);
        i = j;
        firstIdentOnLine = false;
        continue;
      }

      /* Number (int, float, negative, hex) */
      if (isDigit(cc) || ((cc === 45 || cc === 43) && i + 1 < n && isDigit(line.charCodeAt(i + 1)))) {
        var k = i;
        if (cc === 45 || cc === 43) k++;
        if (k + 1 < n && line.charCodeAt(k) === 48 && (line.charCodeAt(k + 1) === 120 || line.charCodeAt(k + 1) === 88)) {
          k += 2;
          while (k < n && isHexDigit(line.charCodeAt(k))) k++;
        } else {
          while (k < n && (isDigit(line.charCodeAt(k)) || line.charCodeAt(k) === 46 || line.charCodeAt(k) === 101 || line.charCodeAt(k) === 69 || line.charCodeAt(k) === 45 || line.charCodeAt(k) === 43)) {
            if ((line.charCodeAt(k) === 45 || line.charCodeAt(k) === 43) && k > i && line.charCodeAt(k - 1) !== 101 && line.charCodeAt(k - 1) !== 69) break;
            k++;
          }
        }
        push(i, k, 'hl-num');
        i = k;
        firstIdentOnLine = false;
        continue;
      }

      /* Identifier */
      if (isIdentStart(cc)) {
        var e = i + 1;
        while (e < n && (isIdentChar(line.charCodeAt(e)) || line.charCodeAt(e) === 45)) e++;
        var word = line.slice(i, e);
        var clsI = 'hl-key';
        if (word === 'true' || word === 'false' || word === 'yes' || word === 'no' || word === 'NULL') {
          clsI = 'hl-num';
        } else if (prevIdent === 'type' && (ARCHETYPE_MAP[word] || ARCHETYPES.length === 0)) {
          clsI = 'hl-arch';
        } else if (DECL_KEYWORDS[word]) {
          clsI = 'hl-kw';
        } else if (ARCHETYPE_MAP[word] && !firstIdentOnLine) {
          clsI = 'hl-arch';
        } else if (DECL_SUB_NS[word] && firstIdentOnLine) {
          clsI = 'hl-ns';
        } else if (/^[A-Z][A-Z0-9_]{2,}$/.test(word)) {
          clsI = 'hl-enum';
        }
        push(i, e, clsI);
        prevIdent = word;
        firstIdentOnLine = false;
        i = e;
        continue;
      }

      i++;
    }

    return { tokens: toks, endState: inBlkCmt ? 1 : 0 };
  }

  /* Match Lua long bracket `[=*[` at index `pos`, returning equals count or -1. */
  function matchLuaLongOpen(line, pos) {
    if (pos >= line.length || line.charCodeAt(pos) !== 91) return -1;
    var p = pos + 1;
    var eq = 0;
    while (p < line.length && line.charCodeAt(p) === 61) { eq++; p++; }
    if (p < line.length && line.charCodeAt(p) === 91) return eq;
    return -1;
  }

  function findLuaLongClose(line, fromIdx, eq) {
    var n = line.length;
    for (var i = fromIdx; i < n; i++) {
      if (line.charCodeAt(i) !== 93) continue;
      var p = i + 1, c = 0;
      while (p < n && line.charCodeAt(p) === 61 && c < eq) { c++; p++; }
      if (c === eq && p < n && line.charCodeAt(p) === 93) return p + 1;
    }
    return -1;
  }

  function lexLuaLine(line, inState) {
    /* State: 0 = normal; 100 + eq = multiline comment; 200 + eq = multiline string */
    var toks = [];
    var n = line.length;
    var i = 0;
    var mode = inState >= 200 ? 2 : (inState >= 100 ? 1 : 0);
    var eqLvl = mode === 2 ? (inState - 200) : (mode === 1 ? (inState - 100) : 0);
    var prevWord = '';

    function push(s, e, cls) { if (e > s) toks.push({ s: s, e: e, cls: cls }); }

    while (i < n) {
      if (mode === 1 || mode === 2) {
        var closeEnd = findLuaLongClose(line, i, eqLvl);
        var clsM = mode === 1 ? 'hl-cmt' : 'hl-str';
        if (closeEnd === -1) {
          push(i, n, clsM);
          return { tokens: toks, endState: (mode === 1 ? 100 : 200) + eqLvl };
        }
        push(i, closeEnd, clsM);
        i = closeEnd;
        mode = 0;
        eqLvl = 0;
        continue;
      }

      var cc = line.charCodeAt(i);
      if (cc <= 32) { i++; continue; }

      /* Comment `--` */
      if (cc === 45 && i + 1 < n && line.charCodeAt(i + 1) === 45) {
        var lbEq = matchLuaLongOpen(line, i + 2);
        if (lbEq >= 0) {
          var afterOpen = i + 4 + lbEq;
          var ce = findLuaLongClose(line, afterOpen, lbEq);
          if (ce === -1) {
            push(i, n, 'hl-cmt');
            return { tokens: toks, endState: 100 + lbEq };
          }
          push(i, ce, 'hl-cmt');
          i = ce;
          continue;
        }
        var rest = line.slice(i);
        if (rest.indexOf('[df-fold:') !== -1) {
          push(i, n, 'ci-fold-token');
        } else if (/^---@(param|type|return|class|field)\b/.test(rest) || /@df:(node|state|section)\b/.test(rest)) {
          push(i, n, 'hl-annot');
        } else {
          push(i, n, 'hl-cmt');
        }
        break;
      }

      /* Multiline string `[=*[` */
      if (cc === 91) {
        var sEq = matchLuaLongOpen(line, i);
        if (sEq >= 0) {
          var ao = i + 2 + sEq;
          var se = findLuaLongClose(line, ao, sEq);
          if (se === -1) {
            push(i, n, 'hl-str');
            return { tokens: toks, endState: 200 + sEq };
          }
          push(i, se, 'hl-str');
          i = se;
          continue;
        }
      }

      /* Quoted string `"..."` or `'...'` */
      if (cc === 34 || cc === 39) {
        var q = cc;
        var j = i + 1;
        while (j < n) {
          var sc = line.charCodeAt(j);
          if (sc === 92) { j += 2; continue; }
          if (sc === q) { j++; break; }
          j++;
        }
        var inner = line.slice(i + 1, j > i + 1 && line.charCodeAt(j - 1) === q ? j - 1 : j);
        push(i, j, looksLikeAssetString(inner, prevWord) ? 'hl-asset' : 'hl-str');
        i = j;
        continue;
      }

      /* Number */
      if (isDigit(cc)) {
        var k = i;
        if (k + 1 < n && cc === 48 && (line.charCodeAt(k + 1) === 120 || line.charCodeAt(k + 1) === 88)) {
          k += 2;
          while (k < n && isHexDigit(line.charCodeAt(k))) k++;
        } else {
          while (k < n && (isDigit(line.charCodeAt(k)) || line.charCodeAt(k) === 46 || line.charCodeAt(k) === 101 || line.charCodeAt(k) === 69)) k++;
        }
        push(i, k, 'hl-num');
        i = k;
        continue;
      }

      /* `on.<hook>` compound token -> .hl-arch */
      if (cc === 111 && i + 3 < n && line.slice(i, i + 3) === 'on.' && (i === 0 || !isIdentChar(line.charCodeAt(i - 1)))) {
        var he = i + 3;
        while (he < n && isIdentChar(line.charCodeAt(he))) he++;
        if (he > i + 3) {
          push(i, he, 'hl-arch');
          prevWord = line.slice(i, he);
          i = he;
          continue;
        }
      }

      /* Identifier */
      if (isIdentStart(cc)) {
        var e = i + 1;
        while (e < n && isIdentChar(line.charCodeAt(e))) e++;
        var word = line.slice(i, e);
        var prevCh = i > 0 ? line.charCodeAt(i - 1) : 0;
        var clsL = '';
        if (word === 'true' || word === 'false' || word === 'nil') {
          clsL = 'hl-num';
        } else if (prevCh !== 46 && prevCh !== 58 && LUA_KEYWORDS[word]) {
          clsL = 'hl-kw';
        } else if (prevCh !== 46 && prevCh !== 58 && LUA_NAMESPACES[word]) {
          clsL = 'hl-ns';
        } else if (/^[A-Z][A-Z0-9_]{2,}$/.test(word)) {
          clsL = 'hl-enum';
        } else if (prevCh === 46 || prevCh === 58) {
          clsL = 'hl-key';
        } else {
          var p2 = e;
          while (p2 < n && line.charCodeAt(p2) <= 32) p2++;
          if (p2 < n && (line.charCodeAt(p2) === 61 || line.charCodeAt(p2) === 40)) clsL = 'hl-key';
        }
        if (clsL) push(i, e, clsL);
        prevWord = word;
        i = e;
        continue;
      }

      i++;
    }

    return { tokens: toks, endState: 0 };
  }

  function lexMapLine(line) {
    var toks = [];
    var n = line.length;
    var i = 0;
    var seenKey = '';
    function push(s, e, cls) { if (e > s) toks.push({ s: s, e: e, cls: cls }); }

    while (i < n) {
      var cc = line.charCodeAt(i);
      if (cc <= 32) { i++; continue; }
      if (cc === 47 && i + 1 < n && line.charCodeAt(i + 1) === 47) {
        var rest = line.slice(i);
        push(i, n, /@df:brush\b/.test(rest) ? 'hl-annot' : 'hl-cmt');
        break;
      }
      if (cc === 47 && i + 1 < n && line.charCodeAt(i + 1) === 42) {
        var ce = line.indexOf('*/', i + 2);
        var endP = ce === -1 ? n : ce + 2;
        push(i, endP, line.slice(i, endP).indexOf('[df-fold:') !== -1 ? 'ci-fold-token' : 'hl-cmt');
        i = endP;
        continue;
      }
      if (cc === 34) {
        var j = i + 1;
        while (j < n && line.charCodeAt(j) !== 34) { if (line.charCodeAt(j) === 92) j++; j++; }
        if (j < n) j++;
        var inner = line.slice(i + 1, j - 1);
        if (!seenKey) {
          seenKey = inner;
          push(i, j, 'hl-key');
        } else if (seenKey === 'classname') {
          push(i, j, 'hl-arch');
        } else if (looksLikeAssetString(inner, seenKey)) {
          push(i, j, 'hl-asset');
        } else {
          push(i, j, 'hl-str');
        }
        i = j;
        continue;
      }
      if (isDigit(cc) || ((cc === 45 || cc === 43) && i + 1 < n && isDigit(line.charCodeAt(i + 1)))) {
        var k = i + 1;
        while (k < n && (isDigit(line.charCodeAt(k)) || line.charCodeAt(k) === 46 || line.charCodeAt(k) === 101 || line.charCodeAt(k) === 45)) k++;
        push(i, k, 'hl-num');
        i = k;
        continue;
      }
      if (isIdentStart(cc)) {
        var e = i + 1;
        while (e < n && (isIdentChar(line.charCodeAt(e)) || line.charCodeAt(e) === 47 || line.charCodeAt(e) === 45 || line.charCodeAt(e) === 46)) e++;
        var w = line.slice(i, e);
        if (w === 'brushDef3' || w === 'patchDef2') push(i, e, 'hl-kw');
        else if (w.indexOf('/') !== -1) push(i, e, 'hl-asset');
        else push(i, e, 'hl-key');
        i = e;
        continue;
      }
      i++;
    }
    return { tokens: toks, endState: 0 };
  }

  var JSON_TOP_KEYS = { id: 1, name: 1, title: 1, author: 1, version: 1, dependencies: 1, 'snapmap-plus': 1, schema: 1 };

  function lexJsonLine(line) {
    var toks = [];
    var n = line.length;
    var i = 0;
    function push(s, e, cls) { if (e > s) toks.push({ s: s, e: e, cls: cls }); }

    while (i < n) {
      var cc = line.charCodeAt(i);
      if (cc <= 32) { i++; continue; }
      if (cc === 47 && i + 1 < n && line.charCodeAt(i + 1) === 42) {
        var ce = line.indexOf('*/', i + 2);
        var ep = ce === -1 ? n : ce + 2;
        push(i, ep, line.slice(i, ep).indexOf('[df-fold:') !== -1 ? 'ci-fold-token' : 'hl-cmt');
        i = ep;
        continue;
      }
      if (cc === 34) {
        var j = i + 1;
        while (j < n) {
          var sc = line.charCodeAt(j);
          if (sc === 92) { j += 2; continue; }
          if (sc === 34) { j++; break; }
          j++;
        }
        var p = j;
        while (p < n && line.charCodeAt(p) <= 32) p++;
        var inner = line.slice(i + 1, j > i + 1 ? j - 1 : j);
        if (p < n && line.charCodeAt(p) === 58) {
          push(i, j, JSON_TOP_KEYS[inner] ? 'hl-ns' : 'hl-key');
        } else if (looksLikeAssetString(inner, '')) {
          push(i, j, 'hl-asset');
        } else {
          push(i, j, 'hl-str');
        }
        i = j;
        continue;
      }
      if (isDigit(cc) || (cc === 45 && i + 1 < n && isDigit(line.charCodeAt(i + 1)))) {
        var k = i + 1;
        while (k < n && (isDigit(line.charCodeAt(k)) || line.charCodeAt(k) === 46 || line.charCodeAt(k) === 101 || line.charCodeAt(k) === 69 || line.charCodeAt(k) === 45 || line.charCodeAt(k) === 43)) k++;
        push(i, k, 'hl-num');
        i = k;
        continue;
      }
      if (isIdentStart(cc)) {
        var e = i + 1;
        while (e < n && isIdentChar(line.charCodeAt(e))) e++;
        var w = line.slice(i, e);
        if (w === 'true' || w === 'false' || w === 'null') push(i, e, 'hl-num');
        i = e;
        continue;
      }
      i++;
    }
    return { tokens: toks, endState: 0 };
  }

  function lexFgaLine(line) {
    var toks = [];
    var n = line.length;
    var i = 0;
    function push(s, e, cls) { if (e > s) toks.push({ s: s, e: e, cls: cls }); }
    while (i < n) {
      var cc = line.charCodeAt(i);
      if (cc <= 32 || cc === 44) { i++; continue; }
      if (cc === 47 && i + 1 < n && line.charCodeAt(i + 1) === 47) { push(i, n, 'hl-cmt'); break; }
      if (cc === 35) { push(i, n, 'hl-cmt'); break; }
      if (isDigit(cc) || cc === 45 || cc === 43 || cc === 46) {
        var k = i + 1;
        while (k < n && (isDigit(line.charCodeAt(k)) || line.charCodeAt(k) === 46 || line.charCodeAt(k) === 101 || line.charCodeAt(k) === 69 || line.charCodeAt(k) === 45 || line.charCodeAt(k) === 43)) k++;
        push(i, k, 'hl-num');
        i = k;
        continue;
      }
      if (isIdentStart(cc)) {
        var e = i + 1;
        while (e < n && isIdentChar(line.charCodeAt(e))) e++;
        push(i, e, 'hl-kw');
        i = e;
        continue;
      }
      i++;
    }
    return { tokens: toks, endState: 0 };
  }

  function lexLineByLang(lang, line, inState) {
    if (lang === 'decl') return lexDeclLine(line, inState);
    if (lang === 'lua') return lexLuaLine(line, inState);
    if (lang === 'map') return lexMapLine(line);
    if (lang === 'json') return lexJsonLine(line);
    if (lang === 'fga') return lexFgaLine(line);
    return { tokens: [], endState: 0 };
  }

  /* Render a single visible line by merging base syntax tokens with squiggle/match/ctrl overlays. */
  function renderDecoratedLineHtml(lineStr, baseTokens, extraSpans) {
    var n = lineStr.length;
    if (n === 0) return '';
    if (!extraSpans || extraSpans.length === 0) {
      if (!baseTokens || baseTokens.length === 0) return esc(lineStr);
      var out = '';
      var pos = 0;
      for (var t = 0; t < baseTokens.length; t++) {
        var tk = baseTokens[t];
        if (tk.s > pos) out += esc(lineStr.slice(pos, tk.s));
        out += '<span class="' + tk.cls + '">' + esc(lineStr.slice(tk.s, tk.e)) + '</span>';
        pos = tk.e;
      }
      if (pos < n) out += esc(lineStr.slice(pos));
      return out;
    }

    /* Collect boundary cut points across [0..n] (typically <= 20 cuts on one line). */
    var cuts = [0, n];
    var i;
    if (baseTokens) {
      for (i = 0; i < baseTokens.length; i++) {
        cuts.push(Math.max(0, Math.min(n, baseTokens[i].s)));
        cuts.push(Math.max(0, Math.min(n, baseTokens[i].e)));
      }
    }
    for (i = 0; i < extraSpans.length; i++) {
      cuts.push(Math.max(0, Math.min(n, extraSpans[i].s)));
      cuts.push(Math.max(0, Math.min(n, extraSpans[i].e)));
    }
    cuts.sort(function (a, b) { return a - b; });

    var html = '';
    for (var c = 0; c < cuts.length - 1; c++) {
      var s = cuts[c], e = cuts[c + 1];
      if (e <= s) continue;
      var clsList = [];
      if (baseTokens) {
        for (i = 0; i < baseTokens.length; i++) {
          if (baseTokens[i].s <= s && baseTokens[i].e >= e) {
            clsList.push(baseTokens[i].cls);
            break;
          }
        }
      }
      for (i = 0; i < extraSpans.length; i++) {
        if (extraSpans[i].s <= s && extraSpans[i].e >= e) {
          clsList.push(extraSpans[i].cls);
        }
      }
      var seg = esc(lineStr.slice(s, e));
      if (clsList.length > 0) {
        html += '<span class="' + clsList.join(' ') + '">' + seg + '</span>';
      } else {
        html += seg;
      }
    }
    return html;
  }

  function highlightTextBlockHtml(text, relPath, categoryHint) {
    var lang = detectLang(relPath, categoryHint);
    var lines = String(text == null ? '' : text).replace(/\r\n/g, '\n').replace(/\r/g, '\n').split('\n');
    var st = 0;
    var out = new Array(lines.length);
    for (var i = 0; i < lines.length; i++) {
      var lx = lexLineByLang(lang, lines[i], st);
      st = lx.endState;
      out[i] = renderDecoratedLineHtml(lines[i], lx.tokens, null);
    }
    return { lang: lang, lineCount: lines.length, html: out.join('\n') };
  }

  /* -------------------------------------------------------------------------
   * Editor Instance Factory
   * ------------------------------------------------------------------------- */
  function create(host) {
    var byId = host.byId;
    var post = host.post;
    var toast = host.toast || function () {};
    var wrap = byId('codeEditorWrap');
    var ta = byId('codeTextarea');
    var pre = byId('codeHighlight');
    var gut = byId('codeGutter');

    /* Mount flush stock / binary read-only banner, sticky scope header, overview ruler, metric ruler, virtual slices, and floating overlays */
    var stockBanner = document.createElement('div');
    stockBanner.id = 'ciStockBanner';
    stockBanner.className = 'ci-stock-banner';
    stockBanner.hidden = true;
    if (wrap) wrap.insertBefore(stockBanner, wrap.firstChild);

    var elStickyScope = document.createElement('div');
    elStickyScope.id = 'ciStickyScope';
    elStickyScope.hidden = true;
    if (wrap) wrap.appendChild(elStickyScope);

    var elOverviewRuler = document.createElement('div');
    elOverviewRuler.id = 'ciOverviewRuler';
    elOverviewRuler.setAttribute('aria-hidden', 'true');
    if (wrap) wrap.appendChild(elOverviewRuler);

    var hlSlice = document.createElement('div');
    hlSlice.className = 'ci-hl-slice';
    var hlLinesHost = document.createElement('div');
    hlLinesHost.className = 'ci-hl-lines';
    var mcLayer = document.createElement('div');
    mcLayer.className = 'ci-mc-layer';
    hlSlice.appendChild(hlLinesHost);
    hlSlice.appendChild(mcLayer);
    if (pre) { pre.innerHTML = ''; pre.appendChild(hlSlice); }

    var gutSlice = document.createElement('div');
    gutSlice.className = 'ci-gut-slice';
    if (gut) { gut.innerHTML = ''; gut.appendChild(gutSlice); }

    var ruler = document.createElement('span');
    ruler.id = 'codeMeasure';
    ruler.className = 'ci-measure-ruler';
    ruler.setAttribute('aria-hidden', 'true');
    ruler.textContent = 'MMMMMMMMMMMMMMMMMMMM';
    document.body.appendChild(ruler);

    var popupShell = document.createElement('div');
    popupShell.id = 'ciPopupShell';
    popupShell.className = 'ci-popup-shell';
    popupShell.hidden = true;
    popupShell.innerHTML = '<div id="ciPopup" role="listbox" aria-label="Code completions"></div>' +
                           '<div id="ciPopupDetail" aria-live="polite"></div>';
    document.body.appendChild(popupShell);
    var elPopup = byId('ciPopup');
    var elPopupDetail = byId('ciPopupDetail');

    var elSigHelp = document.createElement('div');
    elSigHelp.id = 'ciSigHelp';
    elSigHelp.hidden = true;
    document.body.appendChild(elSigHelp);

    var elHoverCard = document.createElement('div');
    elHoverCard.id = 'ciHoverCard';
    elHoverCard.hidden = true;
    document.body.appendChild(elHoverCard);

    var elQuickFix = document.createElement('div');
    elQuickFix.id = 'ciQuickFixMenu';
    elQuickFix.hidden = true;
    document.body.appendChild(elQuickFix);

    var elRenameBox = document.createElement('div');
    elRenameBox.id = 'ciRenameBox';
    elRenameBox.hidden = true;
    elRenameBox.innerHTML =
      '<div class="ci-rename-row">' +
        '<input type="text" id="ciRenameInput" spellcheck="false" autocomplete="off" aria-label="New symbol name">' +
        '<button type="button" class="btn st-btn small" id="ciRenameCommitBtn">Rename</button>' +
      '</div>' +
      '<div class="ci-rename-meta" id="ciRenamePreviewMeta">Enter new name and press Enter to rename</div>';
    document.body.appendChild(elRenameBox);
    var elRenameInput = byId('ciRenameInput');
    var elRenameMeta = byId('ciRenamePreviewMeta');

    /* Flush docked Find / Replace / Go-to-Line bar inside #codeEditorWrap */
    var elFindBar = document.createElement('div');
    elFindBar.className = 'ci-find-bar';
    elFindBar.hidden = true;
    elFindBar.innerHTML =
      '<div class="ci-find-row">' +
        '<input type="text" id="ciFindInput" placeholder="Find..." aria-label="Find text">' +
        '<button type="button" class="ci-find-toggle" id="ciFindCase" title="Match Case">Aa</button>' +
        '<button type="button" class="ci-find-toggle" id="ciFindWord" title="Whole Word">ab</button>' +
        '<button type="button" class="ci-find-toggle" id="ciFindRegex" title="Use Regex">.*</button>' +
        '<span class="ci-find-count" id="ciFindCount">0 of 0</span>' +
        '<button type="button" class="df-icon-btn" id="ciFindPrev" title="Previous Match (Shift+F3)">' + iconSvg('chevron-up') + '</button>' +
        '<button type="button" class="df-icon-btn" id="ciFindNext" title="Next Match (F3)">' + iconSvg('chevron-down') + '</button>' +
        '<button type="button" class="df-icon-btn" id="ciFindClose" title="Close (Esc)">' + iconSvg('x') + '</button>' +
      '</div>' +
      '<div class="ci-find-row" id="ciReplaceRow" hidden>' +
        '<input type="text" id="ciReplaceInput" placeholder="Replace..." aria-label="Replace text">' +
        '<button type="button" class="btn st-btn small" id="ciReplaceOne">Replace</button>' +
        '<button type="button" class="btn st-btn small" id="ciReplaceAll">Replace All</button>' +
      '</div>';
    if (wrap) wrap.appendChild(elFindBar);
    var elFindInput = byId('ciFindInput');
    var elReplaceRow = byId('ciReplaceRow');
    var elReplaceInput = byId('ciReplaceInput');
    var elFindCount = byId('ciFindCount');

    var TAB_STOP = 2;
    var UNDO_LIMIT = 250;
    var undoStacks = {};
    var redoStacks = {};
    var lastUndoStamp = 0;

    function visualColFromChar(lineStr, charCol) {
      var vc = 0;
      var lim = Math.min(lineStr.length, Math.max(0, charCol));
      for (var i = 0; i < lim; i++) {
        if (lineStr.charCodeAt(i) === 9) vc += TAB_STOP - (vc % TAB_STOP);
        else vc += 1;
      }
      return vc;
    }

    function charColFromVisual(lineStr, targetVis) {
      var vc = 0;
      for (var i = 0; i < lineStr.length; i++) {
        var step = (lineStr.charCodeAt(i) === 9) ? (TAB_STOP - (vc % TAB_STOP)) : 1;
        if (vc + step * 0.5 >= targetVis) return i;
        vc += step;
      }
      return lineStr.length;
    }

    function pushUndoSnapshot(force) {
      if (!ta || !S.relPath) return;
      var now = Date.now();
      var key = S.relPath;
      if (!undoStacks[key]) undoStacks[key] = [];
      var st = undoStacks[key];
      var mcCopy = S.multiCursors.length > 1 ? S.multiCursors.map(function (c) { return { anchor: c.anchor, head: c.head, primary: !!c.primary }; }) : null;
      var snap = { v: ta.value, s: ta.selectionStart || 0, e: ta.selectionEnd || 0, t: ta.scrollTop || 0, mc: mcCopy };
      if (!force && st.length > 0 && (now - lastUndoStamp) < 380) {
        return;
      }
      if (st.length > 0 && st[st.length - 1].v === snap.v) return;
      st.push(snap);
      if (st.length > UNDO_LIMIT) st.shift();
      redoStacks[key] = [];
      lastUndoStamp = now;
    }

    function applyUndoRedo(isRedo) {
      if (!ta || !S.relPath || !S.editable) return false;
      var key = S.relPath;
      var src = isRedo ? (redoStacks[key] || []) : (undoStacks[key] || []);
      var dst = isRedo ? (undoStacks[key] = undoStacks[key] || []) : (redoStacks[key] = redoStacks[key] || []);
      if (!src.length) return false;
      var curMc = S.multiCursors.length > 1 ? S.multiCursors.map(function (c) { return { anchor: c.anchor, head: c.head, primary: !!c.primary }; }) : null;
      dst.push({ v: ta.value, s: ta.selectionStart || 0, e: ta.selectionEnd || 0, t: ta.scrollTop || 0, mc: curMc });
      var snap = src.pop();
      ta.value = snap.v;
      ta.setSelectionRange(snap.s, snap.e);
      ta.scrollTop = snap.t;
      S.multiCursors = snap.mc ? snap.mc : [];
      applyIncrementalEdit(snap.v);
      if (host.onDirtyChange) host.onDirtyChange(true);
      scheduleFastLint();
      return true;
    }

    var findState = { open: false, replace: false, caseSens: false, wholeWord: false, regex: false, matches: [], idx: -1 };

    function updateFindBarLayout() {
      if (!wrap) return;
      wrap.classList.toggle('ci-has-find', findState.open);
      wrap.style.setProperty('--ciFindH', findState.open ? (findState.replace ? '61px' : '33px') : '0px');
    }

    function computeFindMatches() {
      findState.matches = [];
      findState.idx = -1;
      if (!ta || !elFindInput) return;
      var q = elFindInput.value;
      if (!q) {
        if (elFindCount) elFindCount.textContent = '0 of 0';
        return;
      }
      var text = ta.value;
      var re;
      try {
        var pat = findState.regex ? q : q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        if (findState.wholeWord) pat = '\\b' + pat + '\\b';
        re = new RegExp(pat, findState.caseSens ? 'g' : 'gi');
      } catch (err) {
        if (elFindCount) elFindCount.textContent = 'Invalid';
        return;
      }
      var m;
      while ((m = re.exec(text)) !== null && findState.matches.length < 5000) {
        if (m[0].length === 0) { re.lastIndex++; continue; }
        findState.matches.push({ start: m.index, end: m.index + m[0].length });
      }
      if (findState.matches.length) {
        var caret = ta.selectionStart || 0;
        findState.idx = 0;
        for (var i = 0; i < findState.matches.length; i++) {
          if (findState.matches[i].start >= caret) { findState.idx = i; break; }
        }
      }
      if (elFindCount) {
        elFindCount.textContent = findState.matches.length ? ((findState.idx + 1) + ' of ' + findState.matches.length) : '0 of 0';
      }
      renderVirtualViewport(true);
    }

    function jumpFindMatch(delta) {
      if (!findState.matches.length || !ta) return;
      findState.idx = (findState.idx + delta + findState.matches.length) % findState.matches.length;
      var hit = findState.matches[findState.idx];
      ta.focus();
      ta.setSelectionRange(hit.start, hit.end);
      var ln = 0;
      for (var i = 0; i < S.lineOffsets.length; i++) {
        if (S.lineOffsets[i] <= hit.start) ln = i; else break;
      }
      ta.scrollTop = Math.max(0, PAD_TOP + ln * LINE_H - Math.round((ta.clientHeight || 400) * 0.35));
      if (elFindCount) elFindCount.textContent = (findState.idx + 1) + ' of ' + findState.matches.length;
      updateCaretAndMatcher();
      renderVirtualViewport(true);
    }

    function openFindBar(showReplace) {
      findState.open = true;
      findState.replace = !!showReplace;
      elFindBar.hidden = false;
      elReplaceRow.hidden = !findState.replace;
      updateFindBarLayout();
      if (ta && ta.selectionEnd > ta.selectionStart) {
        var sel = ta.value.slice(ta.selectionStart, ta.selectionEnd);
        if (sel.indexOf('\n') < 0 && sel.length <= 120) elFindInput.value = sel;
      }
      computeFindMatches();
      elFindInput.focus();
      elFindInput.select();
    }

    function closeFindBar() {
      findState.open = false;
      elFindBar.hidden = true;
      updateFindBarLayout();
      renderVirtualViewport(true);
      if (ta) ta.focus();
    }

    function wireFindBar() {
      if (!elFindInput) return;
      elFindInput.addEventListener('input', computeFindMatches);
      elFindInput.addEventListener('keydown', function (e) {
        if (e.key === 'Enter') { e.preventDefault(); jumpFindMatch(e.shiftKey ? -1 : 1); }
        else if (e.key === 'Escape') { e.preventDefault(); closeFindBar(); }
      });
      elReplaceInput.addEventListener('keydown', function (e) {
        if (e.key === 'Escape') { e.preventDefault(); closeFindBar(); }
      });
      byId('ciFindCase').addEventListener('click', function () {
        findState.caseSens = !findState.caseSens; this.classList.toggle('active', findState.caseSens); computeFindMatches();
      });
      byId('ciFindWord').addEventListener('click', function () {
        findState.wholeWord = !findState.wholeWord; this.classList.toggle('active', findState.wholeWord); computeFindMatches();
      });
      byId('ciFindRegex').addEventListener('click', function () {
        findState.regex = !findState.regex; this.classList.toggle('active', findState.regex); computeFindMatches();
      });
      byId('ciFindPrev').addEventListener('click', function () { jumpFindMatch(-1); });
      byId('ciFindNext').addEventListener('click', function () { jumpFindMatch(1); });
      byId('ciFindClose').addEventListener('click', closeFindBar);
      byId('ciReplaceOne').addEventListener('click', function () {
        if (!S.editable || !findState.matches.length || findState.idx < 0) return;
        pushUndoSnapshot(true);
        var m = findState.matches[findState.idx];
        var rep = elReplaceInput.value || '';
        ta.value = ta.value.slice(0, m.start) + rep + ta.value.slice(m.end);
        ta.setSelectionRange(m.start + rep.length, m.start + rep.length);
        applyIncrementalEdit(ta.value);
        if (host.onDirtyChange) host.onDirtyChange(true);
        computeFindMatches();
        jumpFindMatch(0);
      });
      byId('ciReplaceAll').addEventListener('click', function () {
        if (!S.editable || !findState.matches.length) return;
        pushUndoSnapshot(true);
        var rep = elReplaceInput.value || '';
        var out = ta.value;
        for (var i = findState.matches.length - 1; i >= 0; i--) {
          var m = findState.matches[i];
          out = out.slice(0, m.start) + rep + out.slice(m.end);
        }
        ta.value = out;
        applyIncrementalEdit(out);
        if (host.onDirtyChange) host.onDirtyChange(true);
        computeFindMatches();
      });
    }
    wireFindBar();

    function isInsideComment(lineStr, col0) {
      var inQ = null;
      for (var i = 0; i < Math.min(col0, lineStr.length); i++) {
        var c = lineStr[i];
        var n = lineStr[i + 1] || '';
        if (inQ) {
          if (c === '\\') { i++; continue; }
          if (c === inQ) inQ = null;
        } else {
          if (c === '"' || c === '\'') { inQ = c; continue; }
          if (S.lang === 'lua' && c === '-' && n === '-') return true;
          if (S.lang !== 'lua' && c === '/' && n === '/') return true;
          if (S.lang !== 'lua' && c === '/' && n === '*') return true;
        }
      }
      return false;
    }

    var S = {
      relPath: '',
      category: 'text',
      lang: 'text',
      editable: false,
      stockMeta: null,
      binaryMeta: null,
      binaryViewMode: 'decompiled',
      decompiledText: '',
      hexText: '',
      wordWrap: false,
      charWidth: 6.88,

      /* Virtualized LineModel */
      projText: '',
      lines: [''],
      lineOffsets: new Int32Array([0, 0]),
      endStates: new Int32Array([0]),
      tokenCache: [null],
      renderStart: 0,
      renderEnd: 0,
      renderedDomLines: 0,
      caretLine: 0,
      caretCol: 0,
      multiCursors: [], /* [{ anchor, head, primary }] when > 1 cursors active */
      activeOccWord: '',
      occLineTicks: [],
      flashLine: -1,
      flashTimer: null,
      lastEditMs: 0,

      /* Non-Destructive FoldProjection */
      foldSeq: 0,
      foldedSpans: [], /* [{ id, marker, fullReplacement, originalBlock, hiddenLines }] */
      canonicalBackup: '',

      /* Bracket & Lua keyword-block match pair */
      matchPair: null, /* [{ line, col, len }, { line, col, len }] */

      /* Dual-tier diagnostics */
      fastDiags: [],
      backendFastDiags: [],
      verifyDiags: [],
      mergedDiags: [],

      /* Active rig symbols + bootstrap metadata */
      bootstrapSchema: null,
      superScriptClassCount: 0,
      customGrammarCount: 0,
      rigSymbols: { joints: [], tags: [], submeshes: [], clips: [] },

      /* RPC correlation & timers */
      reqSeq: 1,
      activeCompleteReqId: 0,
      activeSigReqId: 0,
      activeHoverReqId: 0,
      activeLintReqId: 0,
      activeRenameReqId: 0,
      activeFormatReqId: 0,
      lintTimer: null,
      hoverTimer: null,
      renameTimer: null,
      formatFallbackTimer: null,

      /* Active overlay state */
      acOpen: false,
      acItems: [],
      acIndex: 0,
      acReplaceLine: 0,
      acReplaceStartCol: 0,
      acReplaceEndCol: 0,
      clientAcItems: [],

      sigOpen: false,
      hoverOpen: false,
      hoverDefLink: null,
      hoverDiagLine: -1,
      qfOpen: false,
      qfFixes: [],
      qfIndex: 0,
      renameOpen: false,
      renameOldName: '',
      renamePhysLine1: 1,
      renameCol1: 1,
      renameLocalStart: 0,
      renameLocalEnd: 0,
      formatSavedLine1: 1,
      formatSavedCol1: 1,

      /* Ctrl+Click & Alt+Left / Alt+Right history */
      ctrlHeld: false,
      ctrlHoverSpan: null,
      navBack: [],
      navFwd: [],
      pendingReveal: null
    };

    function measureCharWidth() {
      var w = ruler.getBoundingClientRect().width;
      if (w > 20) S.charWidth = w / 20.0;
    }

    /* ---------------------------------------------------------------------
     * FoldProjection Safety & Physical <-> Projected Line Mapping
     * --------------------------------------------------------------------- */
    function expandAllFoldsInString(str) {
      var out = String(str == null ? '' : str);
      if (!S.foldedSpans.length) return out;
      var guard = 0;
      var changed = true;
      while (changed && guard < 128) {
        changed = false;
        guard++;
        for (var i = S.foldedSpans.length - 1; i >= 0; i--) {
          var f = S.foldedSpans[i];
          var idx = out.indexOf(f.marker);
          if (idx !== -1) {
            /* Replace full single-line summary if intact, otherwise marker token */
            var fullIdx = out.indexOf(f.fullReplacement);
            if (fullIdx !== -1) {
              out = out.slice(0, fullIdx) + f.originalBlock + out.slice(fullIdx + f.fullReplacement.length);
            } else {
              out = out.slice(0, idx) + f.originalBlock + out.slice(idx + f.marker.length);
            }
            changed = true;
          }
        }
      }
      return out;
    }

    function getCanonicalText() {
      if (!S.editable && S.binaryMeta && S.binaryViewMode === 'hex') {
        return S.decompiledText;
      }
      var cur = ta ? ta.value : S.projText;
      if (!S.foldedSpans.length) return cur;
      /* Verify no fold marker was corrupted by a partial edit; if missing, restore from backup */
      for (var i = 0; i < S.foldedSpans.length; i++) {
        if (cur.indexOf(S.foldedSpans[i].marker) === -1) {
          return S.canonicalBackup || expandAllFoldsInString(cur);
        }
      }
      return expandAllFoldsInString(cur);
    }

    function findFoldOnProjectedLine(viewLine) {
      if (!S.foldedSpans.length || viewLine < 0 || viewLine >= S.lines.length) return null;
      var ln = S.lines[viewLine];
      if (ln.indexOf('[df-fold:') === -1) return null;
      for (var i = 0; i < S.foldedSpans.length; i++) {
        if (ln.indexOf(S.foldedSpans[i].marker) !== -1) return S.foldedSpans[i];
      }
      return null;
    }

    function projToPhysLine0(viewLine) {
      if (!S.foldedSpans.length) return viewLine;
      var extra = 0;
      var maxL = Math.min(viewLine, S.lines.length);
      for (var i = 0; i < maxL; i++) {
        var f = findFoldOnProjectedLine(i);
        if (f) extra += f.hiddenLines;
      }
      return viewLine + extra;
    }

    function physToProjLine0(physLine0) {
      if (!S.foldedSpans.length) return Math.max(0, Math.min(S.lines.length - 1, physLine0));
      var phys = 0;
      for (var i = 0; i < S.lines.length; i++) {
        var f = findFoldOnProjectedLine(i);
        var span = f ? f.hiddenLines : 0;
        if (physLine0 <= phys + span) return i;
        phys += 1 + span;
      }
      return Math.max(0, S.lines.length - 1);
    }

    /* Detect foldable block end line `[startViewLine .. endViewLine]` in projected lines. */
    function findFoldableBlockEnd(viewLine) {
      if (viewLine < 0 || viewLine >= S.lines.length) return -1;
      if (findFoldOnProjectedLine(viewLine)) return viewLine;
      var ln = S.lines[viewLine];
      var trimmed = ln.trim();
      if (!trimmed) return -1;

      if (S.lang === 'lua') {
        if (/^--/.test(trimmed)) return -1;
        var opensLua = /\b(function|if|for|while|repeat)\b/.test(trimmed) && !/\bend\s*$/.test(trimmed);
        var opensBrace = /\{\s*(--.*)?$/.test(trimmed);
        if (!opensLua && !opensBrace) return -1;
        var depth = 0;
        var limit = Math.min(S.lines.length, viewLine + 1500);
        for (var i = viewLine; i < limit; i++) {
          var code = S.lines[i].replace(/--.*$/, '').replace(/"([^"\\]|\\.)*"|'([^'\\]|\\.)*'/g, '""');
          if (opensBrace) {
            for (var c = 0; c < code.length; c++) {
              if (code.charCodeAt(c) === 123) depth++;
              else if (code.charCodeAt(c) === 125) depth--;
            }
          } else {
            var mOpen = code.match(/\b(function|if|for|while|repeat)\b/g);
            var mClose = code.match(/\b(end|until)\b/g);
            if (mOpen) depth += mOpen.length;
            if (mClose) depth -= mClose.length;
          }
          if (i > viewLine && depth <= 0) return i;
        }
        return -1;
      }

      /* Brace / bracket blocks for .decl, .json, .map */
      if (/^\/\//.test(trimmed)) return -1;
      var openCh = 0, closeCh = 0;
      for (var k = ln.length - 1; k >= 0; k--) {
        var ch = ln.charCodeAt(k);
        if (ch <= 32) continue;
        if (ch === 123) { openCh = 123; closeCh = 125; break; }
        if (ch === 91)  { openCh = 91;  closeCh = 93;  break; }
      }
      if (!openCh && ln.indexOf('{') !== -1 && ln.indexOf('}') === -1) {
        openCh = 123; closeCh = 125;
      }
      if (!openCh) return -1;

      var bDepth = 0;
      var maxScan = Math.min(S.lines.length, viewLine + 2500);
      for (var r = viewLine; r < maxScan; r++) {
        var rl = S.lines[r];
        var inStr = false;
        for (var j = 0; j < rl.length; j++) {
          var rc = rl.charCodeAt(j);
          if (!inStr && rc === 47 && j + 1 < rl.length && rl.charCodeAt(j + 1) === 47) break;
          if (rc === 34 && (j === 0 || rl.charCodeAt(j - 1) !== 92)) { inStr = !inStr; continue; }
          if (inStr) continue;
          if (rc === openCh) bDepth++;
          else if (rc === closeCh) bDepth--;
        }
        if (r > viewLine && bDepth <= 0) return r;
      }
      return -1;
    }

    function toggleFoldAtLine(viewLine) {
      if (!ta || viewLine < 0 || viewLine >= S.lines.length) return false;
      var existing = findFoldOnProjectedLine(viewLine);
      if (existing) {
        var cur = ta.value;
        var pos = cur.indexOf(existing.fullReplacement);
        var nextText;
        if (pos !== -1) {
          nextText = cur.slice(0, pos) + existing.originalBlock + cur.slice(pos + existing.fullReplacement.length);
        } else {
          var mpos = cur.indexOf(existing.marker);
          if (mpos === -1) return false;
          nextText = cur.slice(0, mpos) + existing.originalBlock + cur.slice(mpos + existing.marker.length);
        }
        var idx = S.foldedSpans.indexOf(existing);
        if (idx >= 0) S.foldedSpans.splice(idx, 1);
        ta.value = nextText;
        rebuildFullModel(nextText);
        S.canonicalBackup = getCanonicalText();
        renderVirtualViewport(true);
        return true;
      }

      var endLine = findFoldableBlockEnd(viewLine);
      if (endLine <= viewLine) return false;

      S.canonicalBackup = getCanonicalText();
      var startOff = S.lineOffsets[viewLine];
      var endOff = (endLine + 1 < S.lineOffsets.length)
        ? (endLine + 1 === S.lines.length ? S.projText.length : S.lineOffsets[endLine + 1] - 1)
        : S.projText.length;
      var originalBlock = S.projText.slice(startOff, endOff);
      var hiddenCount = endLine - viewLine;
      var id = ++S.foldSeq;
      var firstLine = S.lines[viewLine];
      var lastLineTrim = S.lines[endLine].trim();
      var marker, fullRep;
      if (S.lang === 'lua') {
        marker = '-- [df-fold:' + id + ':' + hiddenCount + ' lines] ' + (lastLineTrim || 'end');
        fullRep = firstLine + ' ' + marker;
      } else {
        marker = '/* [df-fold:' + id + ':' + hiddenCount + ' lines] */';
        fullRep = firstLine + ' ' + marker + (lastLineTrim ? ' ' + lastLineTrim : '');
      }
      S.foldedSpans.push({
        id: id,
        marker: marker,
        fullReplacement: fullRep,
        originalBlock: originalBlock,
        hiddenLines: hiddenCount
      });
      var projected = S.projText.slice(0, startOff) + fullRep + S.projText.slice(endOff);
      ta.value = projected;
      rebuildFullModel(projected);
      renderVirtualViewport(true);
      return true;
    }

    function unfoldAll() {
      if (!S.foldedSpans.length || !ta) return false;
      var canon = getCanonicalText();
      S.foldedSpans.length = 0;
      ta.value = canon;
      rebuildFullModel(canon);
      S.canonicalBackup = canon;
      renderVirtualViewport(true);
      return true;
    }

    function autoUnfoldSelectionIfNeeded() {
      if (!S.foldedSpans.length || !ta) return;
      var s0 = ta.selectionStart || 0;
      var s1 = ta.selectionEnd || s0;
      var l0 = offsetToLineCol(s0).line;
      var l1 = offsetToLineCol(s1).line;
      for (var ln = l0; ln <= l1; ln++) {
        if (findFoldOnProjectedLine(ln)) {
          toggleFoldAtLine(ln);
          return;
        }
      }
    }

    /* ---------------------------------------------------------------------
     * Incremental LineModel & State-Machine Re-Lexer
     * --------------------------------------------------------------------- */
    function rebuildFullModel(text) {
      S.projText = text;
      S.lines = text.split('\n');
      var n = S.lines.length;
      S.lineOffsets = new Int32Array(n + 1);
      S.endStates = new Int32Array(n);
      S.tokenCache = new Array(n);
      var off = 0;
      var st = 0;
      for (var i = 0; i < n; i++) {
        S.lineOffsets[i] = off;
        off += S.lines[i].length + 1;
        var res = lexLineByLang(S.lang, S.lines[i], st);
        S.tokenCache[i] = res.tokens;
        S.endStates[i] = res.endState;
        st = res.endState;
      }
      S.lineOffsets[n] = text.length;
      S.renderStart = -1;
      S.renderEnd = -1;
    }

    function offsetToLineCol(charOffset) {
      var n = S.lines.length;
      if (n === 0) return { line: 0, col: 0 };
      var target = Math.max(0, Math.min(S.projText.length, charOffset));
      var lo = 0, hi = n - 1;
      while (lo <= hi) {
        var mid = (lo + hi) >>> 1;
        var start = S.lineOffsets[mid];
        var nextStart = (mid + 1 < n) ? S.lineOffsets[mid + 1] : (S.projText.length + 1);
        if (target < start) hi = mid - 1;
        else if (target >= nextStart) lo = mid + 1;
        else return { line: mid, col: target - start };
      }
      var last = n - 1;
      return { line: last, col: Math.max(0, target - S.lineOffsets[last]) };
    }

    function applyIncrementalEdit(newText) {
      var t0 = performance.now();
      var oldText = S.projText;
      if (newText === oldText) return;

      /* If any active fold marker was touched directly, restore & rebuild cleanly */
      if (S.foldedSpans.length > 0) {
        for (var fi = 0; fi < S.foldedSpans.length; fi++) {
          if (newText.indexOf(S.foldedSpans[fi].marker) === -1) {
            S.foldedSpans.splice(fi, 1);
            fi--;
          }
        }
      }

      var oldLen = oldText.length;
      var newLen = newText.length;
      var minLen = oldLen < newLen ? oldLen : newLen;
      var p = 0;
      while (p < minLen && oldText.charCodeAt(p) === newText.charCodeAt(p)) p++;

      var oldEnd = oldLen;
      var newEnd = newLen;
      while (oldEnd > p && newEnd > p && oldText.charCodeAt(oldEnd - 1) === newText.charCodeAt(newEnd - 1)) {
        oldEnd--;
        newEnd--;
      }

      var startLine = offsetToLineCol(p).line;
      var oldEndLine = offsetToLineCol(oldEnd).line;
      var oldLineCount = S.lines.length;

      var sliceStart = S.lineOffsets[startLine];
      var oldSliceEnd = (oldEndLine + 1 < oldLineCount) ? (S.lineOffsets[oldEndLine + 1] - 1) : oldLen;
      var newSliceEnd = newLen - (oldLen - oldSliceEnd);
      var repLines = newText.slice(sliceStart, newSliceEnd).split('\n');

      var removeCount = oldEndLine - startLine + 1;
      var deltaLines = repLines.length - removeCount;
      var nextLineCount = oldLineCount + deltaLines;

      if (deltaLines === 0) {
        for (var r = 0; r < repLines.length; r++) {
          S.lines[startLine + r] = repLines[r];
          S.tokenCache[startLine + r] = null;
        }
      } else {
        var spliceArgs = [startLine, removeCount].concat(repLines);
        Array.prototype.splice.apply(S.lines, spliceArgs);
        var tokArgs = [startLine, removeCount].concat(new Array(repLines.length));
        Array.prototype.splice.apply(S.tokenCache, tokArgs);
        var nextStates = new Int32Array(nextLineCount);
        if (startLine > 0) nextStates.set(S.endStates.subarray(0, startLine), 0);
        if (oldEndLine + 1 < oldLineCount) {
          nextStates.set(S.endStates.subarray(oldEndLine + 1, oldLineCount), startLine + repLines.length);
        }
        S.endStates = nextStates;
        S.lineOffsets = new Int32Array(nextLineCount + 1);
        for (var oi = 0; oi < startLine; oi++) {
          S.lineOffsets[oi] = (oi === 0) ? 0 : (S.lineOffsets[oi - 1] + S.lines[oi - 1].length + 1);
        }
      }

      S.projText = newText;
      var off = (startLine === 0) ? 0 : (S.lineOffsets[startLine - 1] + S.lines[startLine - 1].length + 1);
      for (var li = startLine; li < nextLineCount; li++) {
        S.lineOffsets[li] = off;
        off += S.lines[li].length + 1;
      }
      S.lineOffsets[nextLineCount] = newLen;

      /* Incremental forward re-lex stopping as soon as endState converges */
      var inSt = startLine > 0 ? S.endStates[startLine - 1] : 0;
      var minStop = startLine + repLines.length;
      for (var k = startLine; k < nextLineCount; k++) {
        var prevSt = S.endStates[k];
        var lexed = lexLineByLang(S.lang, S.lines[k], inSt);
        S.tokenCache[k] = lexed.tokens;
        S.endStates[k] = lexed.endState;
        inSt = lexed.endState;
        if (k + 1 >= minStop && lexed.endState === prevSt) break;
      }

      if (!S.foldedSpans.length) S.canonicalBackup = newText;
      else S.canonicalBackup = getCanonicalText();

      updateCaretAndMatcher();
      renderVirtualViewport(true);
      S.lastEditMs = performance.now() - t0;
    }

    /* ---------------------------------------------------------------------
     * Bracket, Brace & Lua Keyword-Block Matcher (.ci-match-box)
     * --------------------------------------------------------------------- */
    function isInCommentOrString(lineIdx, colIdx) {
      var toks = S.tokenCache[lineIdx];
      if (!toks) {
        var inSt = lineIdx > 0 ? S.endStates[lineIdx - 1] : 0;
        var lx = lexLineByLang(S.lang, S.lines[lineIdx], inSt);
        toks = S.tokenCache[lineIdx] = lx.tokens;
      }
      for (var i = 0; i < toks.length; i++) {
        var t = toks[i];
        if (colIdx >= t.s && colIdx < t.e) {
          return t.cls === 'hl-cmt' || t.cls === 'hl-str' || t.cls === 'hl-asset' || t.cls === 'hl-annot';
        }
      }
      return false;
    }

    function computeBracketOrLuaMatch(line0, col0) {
      if (line0 < 0 || line0 >= S.lines.length) return null;
      var ln = S.lines[line0];
      var PAIRS = { '{': '}', '(': ')', '[': ']', '}': '{', ')': '(', ']': '[' };
      var IS_OPEN = { '{': 1, '(': 1, '[': 1 };

      /* 1. Check adjacent character at col0 or col0 - 1 for { } ( ) [ ] */
      var checkCols = [col0, col0 - 1];
      for (var ci = 0; ci < 2; ci++) {
        var c = checkCols[ci];
        if (c < 0 || c >= ln.length) continue;
        var ch = ln.charAt(c);
        if (!PAIRS[ch] || isInCommentOrString(line0, c)) continue;
        var partner = PAIRS[ch];
        var forward = !!IS_OPEN[ch];
        var depth = 0;
        if (forward) {
          var maxL = Math.min(S.lines.length, line0 + 1500);
          for (var r = line0; r < maxL; r++) {
            var rl = S.lines[r];
            for (var j = (r === line0 ? c : 0); j < rl.length; j++) {
              var rc = rl.charAt(j);
              if ((rc === ch || rc === partner) && !isInCommentOrString(r, j)) {
                if (rc === ch) depth++;
                else {
                  depth--;
                  if (depth === 0) {
                    return [{ line: line0, col: c, len: 1 }, { line: r, col: j, len: 1 }];
                  }
                }
              }
            }
          }
        } else {
          var minL = Math.max(0, line0 - 1500);
          for (var rb = line0; rb >= minL; rb--) {
            var rbl = S.lines[rb];
            for (var jb = (rb === line0 ? c : rbl.length - 1); jb >= 0; jb--) {
              var rbc = rbl.charAt(jb);
              if ((rbc === ch || rbc === partner) && !isInCommentOrString(rb, jb)) {
                if (rbc === ch) depth++;
                else {
                  depth--;
                  if (depth === 0) {
                    return [{ line: rb, col: jb, len: 1 }, { line: line0, col: c, len: 1 }];
                  }
                }
              }
            }
          }
        }
      }

      /* 2. Lua keyword-block matcher: function / if / for / while / repeat <-> end / until */
      if (S.lang === 'lua') {
        var s = col0;
        if (s >= ln.length || !isIdentChar(ln.charCodeAt(s))) {
          if (s > 0 && isIdentChar(ln.charCodeAt(s - 1))) s--;
        }
        if (s >= 0 && s < ln.length && isIdentChar(ln.charCodeAt(s)) && !isInCommentOrString(line0, s)) {
          var ws = s, we = s + 1;
          while (ws > 0 && isIdentChar(ln.charCodeAt(ws - 1))) ws--;
          while (we < ln.length && isIdentChar(ln.charCodeAt(we))) we++;
          var kw = ln.slice(ws, we);
          var LUA_OPEN = { 'function': 1, 'if': 1, 'for': 1, 'while': 1, 'repeat': 1 };
          var LUA_CLOSE = { 'end': 1, 'until': 1 };
          if (LUA_OPEN[kw] || LUA_CLOSE[kw]) {
            var fwd = !!LUA_OPEN[kw];
            var kDepth = 0;
            var bound = fwd ? Math.min(S.lines.length, line0 + 1500) : Math.max(-1, line0 - 1500);
            var step = fwd ? 1 : -1;
            for (var lr = line0; lr !== bound; lr += step) {
              var toks = S.tokenCache[lr];
              if (!toks) {
                var st0 = lr > 0 ? S.endStates[lr - 1] : 0;
                toks = S.tokenCache[lr] = lexLineByLang('lua', S.lines[lr], st0).tokens;
              }
              var tStart = fwd ? 0 : toks.length - 1;
              var tEnd = fwd ? toks.length : -1;
              for (var ti = tStart; ti !== tEnd; ti += step) {
                var tk = toks[ti];
                if (tk.cls !== 'hl-kw') continue;
                if (lr === line0 && ((fwd && tk.s < ws) || (!fwd && tk.s > ws))) continue;
                var w = S.lines[lr].slice(tk.s, tk.e);
                if (LUA_OPEN[w]) kDepth += fwd ? 1 : -1;
                else if (LUA_CLOSE[w]) kDepth += fwd ? -1 : 1;
                if (kDepth === 0 && !(lr === line0 && tk.s === ws)) {
                  return [{ line: line0, col: ws, len: we - ws }, { line: lr, col: tk.s, len: tk.e - tk.s }];
                }
              }
            }
          }
        }
      }
      return null;
    }

    /* ---------------------------------------------------------------------
     * Multi-Cursor, Word-Occurrence, Indent Guides, Sticky Scope & Overview Ruler
     * --------------------------------------------------------------------- */
    function getWordRangeAtOffset(text, off) {
      var n = text.length;
      if (!n) return null;
      var pos = Math.max(0, Math.min(n, off));
      if (pos === n || !isIdentChar(text.charCodeAt(pos))) {
        if (pos > 0 && isIdentChar(text.charCodeAt(pos - 1))) pos--;
        else return null;
      }
      var s = pos, e = pos + 1;
      while (s > 0 && isIdentChar(text.charCodeAt(s - 1))) s--;
      while (e < n && isIdentChar(text.charCodeAt(e))) e++;
      return (e > s) ? { start: s, end: e, word: text.slice(s, e) } : null;
    }

    function normalizeMultiCursors(list) {
      var maxLen = S.projText.length;
      if (!Array.isArray(list) || list.length <= 1) {
        if (Array.isArray(list) && list.length === 1 && ta) {
          var only = list[0];
          var os = Math.max(0, Math.min(maxLen, Math.min(only.anchor, only.head)));
          var oe = Math.max(0, Math.min(maxLen, Math.max(only.anchor, only.head)));
          ta.setSelectionRange(os, oe);
        }
        S.multiCursors = [];
        return;
      }
      var clamped = [];
      for (var i = 0; i < list.length; i++) {
        var c = list[i];
        var a = Math.max(0, Math.min(maxLen, c.anchor));
        var h = Math.max(0, Math.min(maxLen, c.head));
        clamped.push({
          anchor: a,
          head: h,
          start: Math.min(a, h),
          end: Math.max(a, h),
          primary: !!c.primary
        });
      }
      clamped.sort(function (x, y) {
        if (x.start !== y.start) return x.start - y.start;
        return x.end - y.end;
      });
      var merged = [clamped[0]];
      for (var j = 1; j < clamped.length; j++) {
        var prev = merged[merged.length - 1];
        var cur = clamped[j];
        if (cur.start < prev.end || (cur.start === prev.start && cur.end === prev.end)) {
          var newStart = Math.min(prev.start, cur.start);
          var newEnd = Math.max(prev.end, cur.end);
          prev.start = newStart;
          prev.end = newEnd;
          prev.anchor = newStart;
          prev.head = newEnd;
          prev.primary = prev.primary || cur.primary;
        } else {
          merged.push(cur);
        }
      }
      if (merged.length <= 1) {
        if (merged.length === 1 && ta) {
          ta.setSelectionRange(merged[0].start, merged[0].end);
        }
        S.multiCursors = [];
        return;
      }
      var hasPrim = false;
      for (var p = 0; p < merged.length; p++) {
        if (merged[p].primary) { hasPrim = true; break; }
      }
      if (!hasPrim) merged[merged.length - 1].primary = true;
      S.multiCursors = merged;
      if (ta) {
        var prim = merged[merged.length - 1];
        for (var q = 0; q < merged.length; q++) {
          if (merged[q].primary) { prim = merged[q]; break; }
        }
        ta.setSelectionRange(prim.start, prim.end);
      }
    }

    function clearMultiCursors() {
      if (S.multiCursors.length <= 1) {
        S.multiCursors = [];
        return false;
      }
      var prim = S.multiCursors[0];
      for (var i = 0; i < S.multiCursors.length; i++) {
        if (S.multiCursors[i].primary) { prim = S.multiCursors[i]; break; }
      }
      S.multiCursors = [];
      if (ta && prim) {
        var s = Math.min(prim.anchor, prim.head);
        var e = Math.max(prim.anchor, prim.head);
        ta.setSelectionRange(s, e);
      }
      updateCaretAndMatcher();
      renderVirtualViewport(true);
      return true;
    }

    function addNextOccurrence() {
      if (!ta) return false;
      autoUnfoldSelectionIfNeeded();
      var txt = ta.value;
      if (!txt) return false;

      if (S.multiCursors.length <= 1) {
        var s0 = ta.selectionStart || 0;
        var e0 = ta.selectionEnd || s0;
        if (s0 === e0) {
          var wr = getWordRangeAtOffset(txt, s0);
          if (!wr) return false;
          s0 = wr.start;
          e0 = wr.end;
          ta.setSelectionRange(s0, e0);
        }
        var needle0 = txt.slice(s0, e0);
        if (!needle0) return false;
        var nextIdx0 = txt.indexOf(needle0, e0);
        if (nextIdx0 === -1) nextIdx0 = txt.indexOf(needle0, 0);
        if (nextIdx0 !== -1 && nextIdx0 !== s0) {
          normalizeMultiCursors([
            { anchor: s0, head: e0, primary: false },
            { anchor: nextIdx0, head: nextIdx0 + needle0.length, primary: true }
          ]);
          scrollOffsetIntoView(nextIdx0);
        }
        updateCaretAndMatcher();
        renderVirtualViewport(true);
        return S.multiCursors.length > 1;
      }

      var lastC = S.multiCursors[S.multiCursors.length - 1];
      for (var pi = 0; pi < S.multiCursors.length; pi++) {
        if (S.multiCursors[pi].primary) { lastC = S.multiCursors[pi]; break; }
      }
      var needle = txt.slice(Math.min(lastC.anchor, lastC.head), Math.max(lastC.anchor, lastC.head));
      if (!needle) return false;

      var searchFrom = Math.max(lastC.anchor, lastC.head);
      var foundIdx = -1;
      for (var pass = 0; pass < 2 && foundIdx === -1; pass++) {
        var pos = pass === 0 ? searchFrom : 0;
        var limit = pass === 0 ? txt.length : searchFrom;
        while (pos <= limit) {
          var hit = txt.indexOf(needle, pos);
          if (hit === -1 || (pass === 1 && hit >= searchFrom)) break;
          var hitEnd = hit + needle.length;
          var taken = false;
          for (var ci = 0; ci < S.multiCursors.length; ci++) {
            var cs = Math.min(S.multiCursors[ci].anchor, S.multiCursors[ci].head);
            var ce = Math.max(S.multiCursors[ci].anchor, S.multiCursors[ci].head);
            if (hit < ce && hitEnd > cs) { taken = true; break; }
          }
          if (!taken) { foundIdx = hit; break; }
          pos = hit + 1;
        }
      }
      if (foundIdx === -1) return false;

      var nextList = S.multiCursors.map(function (c) {
        return { anchor: c.anchor, head: c.head, primary: false };
      });
      nextList.push({ anchor: foundIdx, head: foundIdx + needle.length, primary: true });
      normalizeMultiCursors(nextList);
      scrollOffsetIntoView(foundIdx);
      updateCaretAndMatcher();
      renderVirtualViewport(true);
      return true;
    }

    function selectAllOccurrences() {
      if (!ta) return false;
      autoUnfoldSelectionIfNeeded();
      var txt = ta.value;
      var s0 = ta.selectionStart || 0;
      var e0 = ta.selectionEnd || s0;
      var wholeWordOnly = false;
      if (s0 === e0) {
        var wr = getWordRangeAtOffset(txt, s0);
        if (!wr) return false;
        s0 = wr.start;
        e0 = wr.end;
        wholeWordOnly = true;
      }
      var needle = txt.slice(s0, e0);
      if (!needle) return false;
      var hits = [];
      var pos = 0;
      while (pos <= txt.length - needle.length && hits.length < 2000) {
        var idx = txt.indexOf(needle, pos);
        if (idx === -1) break;
        var endIdx = idx + needle.length;
        var ok = true;
        if (wholeWordOnly) {
          if (idx > 0 && isIdentChar(txt.charCodeAt(idx - 1))) ok = false;
          if (endIdx < txt.length && isIdentChar(txt.charCodeAt(endIdx))) ok = false;
        }
        if (ok) {
          hits.push({ anchor: idx, head: endIdx, primary: (idx === s0) });
          pos = endIdx;
        } else {
          pos = idx + 1;
        }
      }
      if (hits.length <= 1) {
        if (hits.length === 1) ta.setSelectionRange(hits[0].anchor, hits[0].head);
        S.multiCursors = [];
      } else {
        normalizeMultiCursors(hits);
      }
      updateCaretAndMatcher();
      renderVirtualViewport(true);
      return hits.length > 1;
    }

    function addCursorVertical(dir) {
      if (!ta) return false;
      var baseList = S.multiCursors.length > 1
        ? S.multiCursors.map(function (c) { return { anchor: c.anchor, head: c.head, primary: false }; })
        : [{ anchor: ta.selectionStart || 0, head: ta.selectionEnd || 0, primary: false }];
      var edge = dir < 0 ? baseList[0] : baseList[baseList.length - 1];
      var lc = offsetToLineCol(edge.head);
      var targetLine = lc.line + (dir < 0 ? -1 : 1);
      if (targetLine < 0 || targetLine >= S.lines.length) return false;
      var visCol = visualColFromChar(S.lines[lc.line] || '', lc.col);
      var targetCol = charColFromVisual(S.lines[targetLine] || '', visCol);
      var off = S.lineOffsets[targetLine] + Math.min(S.lines[targetLine].length, targetCol);
      baseList.push({ anchor: off, head: off, primary: true });
      normalizeMultiCursors(baseList);
      scrollOffsetIntoView(off);
      updateCaretAndMatcher();
      renderVirtualViewport(true);
      return S.multiCursors.length > 1;
    }

    function toggleCursorAtOffset(off) {
      if (!ta) return false;
      var baseList = S.multiCursors.length > 1
        ? S.multiCursors.map(function (c) { return { anchor: c.anchor, head: c.head, primary: !!c.primary }; })
        : [{ anchor: ta.selectionStart || 0, head: ta.selectionEnd || 0, primary: false }];
      var existingIdx = -1;
      for (var i = 0; i < baseList.length; i++) {
        var cs = Math.min(baseList[i].anchor, baseList[i].head);
        var ce = Math.max(baseList[i].anchor, baseList[i].head);
        if (off >= cs && off <= ce && cs === ce && cs === off) {
          existingIdx = i;
          break;
        }
      }
      if (existingIdx >= 0 && baseList.length > 1) {
        baseList.splice(existingIdx, 1);
      } else if (existingIdx < 0) {
        for (var j = 0; j < baseList.length; j++) baseList[j].primary = false;
        baseList.push({ anchor: off, head: off, primary: true });
      }
      normalizeMultiCursors(baseList);
      ta.focus();
      updateCaretAndMatcher();
      renderVirtualViewport(true);
      return true;
    }

    function scrollOffsetIntoView(off) {
      if (!ta) return;
      var lc = offsetToLineCol(off);
      var y = PAD_TOP + lc.line * LINE_H;
      var vpH = ta.clientHeight || 420;
      if (y < ta.scrollTop + LINE_H) {
        ta.scrollTop = Math.max(0, y - LINE_H);
      } else if (y + LINE_H * 2 > ta.scrollTop + vpH) {
        ta.scrollTop = Math.max(0, y - vpH + LINE_H * 3);
      }
    }

    function applyMultiCursorEdits(buildSpecFn, forceUndo) {
      if (!ta || !S.editable || S.multiCursors.length <= 1) return false;
      pushUndoSnapshot(forceUndo !== false);
      var txt = ta.value;
      var specs = [];
      for (var i = 0; i < S.multiCursors.length; i++) {
        var c = S.multiCursors[i];
        var sp = buildSpecFn({
          anchor: c.anchor,
          head: c.head,
          start: Math.min(c.anchor, c.head),
          end: Math.max(c.anchor, c.head),
          primary: !!c.primary
        }, i, txt);
        if (!sp) continue;
        specs.push(sp);
      }
      if (!specs.length) return false;
      specs.sort(function (a, b) { return a.replaceStart - b.replaceStart; });

      /* Apply edits cleanly with exact offset tracking across all cursors */
      var out = '';
      var lastPos = 0;
      var nextCursors = [];
      for (var k = 0; k < specs.length; k++) {
        var s = specs[k];
        var rs = Math.max(lastPos, Math.min(txt.length, s.replaceStart));
        var re = Math.max(rs, Math.min(txt.length, s.replaceEnd));
        out += txt.slice(lastPos, rs);
        var baseNew = out.length;
        var ins = String(s.insertText == null ? '' : s.insertText);
        out += ins;
        var relA = (typeof s.newRelAnchor === 'number') ? s.newRelAnchor : ins.length;
        var relH = (typeof s.newRelHead === 'number') ? s.newRelHead : ins.length;
        nextCursors.push({
          anchor: baseNew + relA,
          head: baseNew + relH,
          primary: !!s.primary
        });
        lastPos = re;
      }
      out += txt.slice(lastPos);

      ta.value = out;
      rebuildOrIncrementalForMulti(out);
      normalizeMultiCursors(nextCursors);
      updateCaretAndMatcher();
      renderVirtualViewport(true);
      if (host.onDirtyChange) host.onDirtyChange(true);
      scheduleFastLint();
      return true;
    }

    function rebuildOrIncrementalForMulti(nextText) {
      if (S.multiCursors.length > 8) {
        rebuildFullModel(nextText);
        if (!S.foldedSpans.length) S.canonicalBackup = nextText;
        else S.canonicalBackup = getCanonicalText();
      } else {
        applyIncrementalEdit(nextText);
      }
    }

    function moveMultiCursors(key, shiftKey) {
      if (S.multiCursors.length <= 1 || !ta) return false;
      var maxLen = S.projText.length;
      var next = [];
      for (var i = 0; i < S.multiCursors.length; i++) {
        var c = S.multiCursors[i];
        var s = Math.min(c.anchor, c.head);
        var e = Math.max(c.anchor, c.head);
        var h = c.head;
        var lc = offsetToLineCol(h);
        var newH = h;
        if (key === 'ArrowLeft') {
          if (!shiftKey && s !== e) newH = s;
          else newH = Math.max(0, h - 1);
        } else if (key === 'ArrowRight') {
          if (!shiftKey && s !== e) newH = e;
          else newH = Math.min(maxLen, h + 1);
        } else if (key === 'Home') {
          var lineStrH = S.lines[lc.line] || '';
          var firstNonWs = 0;
          while (firstNonWs < lineStrH.length && lineStrH.charCodeAt(firstNonWs) <= 32) firstNonWs++;
          var targetColH = (lc.col === firstNonWs) ? 0 : firstNonWs;
          newH = S.lineOffsets[lc.line] + targetColH;
        } else if (key === 'End') {
          newH = S.lineOffsets[lc.line] + (S.lines[lc.line] ? S.lines[lc.line].length : 0);
        } else if (key === 'ArrowUp' || key === 'ArrowDown') {
          var tLine = Math.max(0, Math.min(S.lines.length - 1, lc.line + (key === 'ArrowUp' ? -1 : 1)));
          var vCol = visualColFromChar(S.lines[lc.line] || '', lc.col);
          var tCol = charColFromVisual(S.lines[tLine] || '', vCol);
          newH = S.lineOffsets[tLine] + Math.min(S.lines[tLine].length, tCol);
        }
        next.push({
          anchor: shiftKey ? c.anchor : newH,
          head: newH,
          primary: !!c.primary
        });
      }
      normalizeMultiCursors(next);
      updateCaretAndMatcher();
      renderVirtualViewport(true);
      return true;
    }

    function computeOccurrenceState() {
      S.activeOccWord = '';
      S.occLineTicks = [];
      if (!ta || findState.open) return;
      var s0 = ta.selectionStart || 0;
      var e0 = ta.selectionEnd || s0;
      var cand = '';
      if (e0 > s0 && (e0 - s0) >= 2 && (e0 - s0) <= 64) {
        var sub = S.projText.slice(s0, e0);
        if (/^[A-Za-z_][A-Za-z0-9_]*$/.test(sub)) cand = sub;
      } else if (s0 === e0 && S.multiCursors.length <= 1) {
        var wr = getWordRangeAtOffset(S.projText, s0);
        if (wr && wr.word.length >= 2 && wr.word.length <= 64 && /^[A-Za-z_][A-Za-z0-9_]*$/.test(wr.word)) {
          cand = wr.word;
        }
      }
      if (!cand || LUA_KEYWORDS[cand]) return;
      S.activeOccWord = cand;
      if (S.lines.length <= 5000) {
        var ticks = [];
        var wLen = cand.length;
        for (var i = 0; i < S.lines.length && ticks.length < 180; i++) {
          var ln = S.lines[i];
          var idx = ln.indexOf(cand);
          while (idx !== -1) {
            var beforeOk = (idx === 0 || !isIdentChar(ln.charCodeAt(idx - 1)));
            var afterOk = (idx + wLen >= ln.length || !isIdentChar(ln.charCodeAt(idx + wLen)));
            if (beforeOk && afterOk) { ticks.push(i); break; }
            idx = ln.indexOf(cand, idx + 1);
          }
        }
        S.occLineTicks = ticks;
      }
    }

    function updateCaretAndMatcher() {
      if (!ta) return;
      var curOff = ta.selectionStart || 0;
      if (S.multiCursors.length > 1) {
        for (var i = 0; i < S.multiCursors.length; i++) {
          if (S.multiCursors[i].primary) { curOff = S.multiCursors[i].head; break; }
        }
      }
      var lc = offsetToLineCol(curOff);
      S.caretLine = lc.line;
      S.caretCol = lc.col;
      S.matchPair = computeBracketOrLuaMatch(lc.line, lc.col);
      computeOccurrenceState();
      var physLn1 = projToPhysLine0(lc.line) + 1;
      var cCount = S.multiCursors.length > 1 ? S.multiCursors.length : 1;
      if (host.onCursorChange) host.onCursorChange(physLn1, lc.col + 1, cCount);
    }

    /* ---------------------------------------------------------------------
     * Virtualized Viewport & 4-Slot Interactive Gutter Renderer
     * --------------------------------------------------------------------- */
    function syncScrollbarInsets() {
      if (!ta || !wrap) return;
      var sbW = Math.max(0, ta.offsetWidth - ta.clientWidth);
      var sbH = Math.max(0, ta.offsetHeight - ta.clientHeight);
      wrap.style.setProperty('--ce-scroll-width', sbW + 'px');
      wrap.style.setProperty('--ce-scroll-height', sbH + 'px');
    }

    function diagMapForProjectedLine(viewLine) {
      var phys1 = projToPhysLine0(viewLine) + 1;
      var fold = findFoldOnProjectedLine(viewLine);
      var physEnd1 = fold ? (phys1 + fold.hiddenLines) : phys1;
      var hits = [];
      for (var i = 0; i < S.mergedDiags.length; i++) {
        var d = S.mergedDiags[i];
        var dl = d.line || 1;
        if (dl >= phys1 && dl <= physEnd1) hits.push(d);
      }
      return hits;
    }

    function leadingVisualIndent(lineStr) {
      var vc = 0;
      for (var i = 0; i < lineStr.length; i++) {
        var cc = lineStr.charCodeAt(i);
        if (cc === 32) vc += 1;
        else if (cc === 9) vc += TAB_STOP - (vc % TAB_STOP);
        else return vc;
      }
      return -1; /* blank line */
    }

    function effectiveLineIndent(v) {
      var ind = leadingVisualIndent(S.lines[v] || '');
      if (ind >= 0) return ind;
      var prevInd = 0, nextInd = 0;
      for (var p = v - 1; p >= Math.max(0, v - 8); p--) {
        var pi = leadingVisualIndent(S.lines[p] || '');
        if (pi >= 0) { prevInd = pi; break; }
      }
      for (var n = v + 1; n <= Math.min(S.lines.length - 1, v + 8); n++) {
        var ni = leadingVisualIndent(S.lines[n] || '');
        if (ni >= 0) { nextInd = ni; break; }
      }
      return Math.min(prevInd, nextInd);
    }

    function computeActiveIndentScope() {
      var curInd = effectiveLineIndent(S.caretLine);
      if (curInd < 2) return null;
      var guideCol = Math.floor((curInd - 1) / 2) * 2;
      var sLine = S.caretLine, eLine = S.caretLine;
      for (var u = S.caretLine - 1; u >= Math.max(0, S.caretLine - 400); u--) {
        var ui = leadingVisualIndent(S.lines[u] || '');
        if (ui >= 0 && ui <= guideCol) { sLine = u + 1; break; }
        sLine = u;
      }
      for (var d = S.caretLine + 1; d <= Math.min(S.lines.length - 1, S.caretLine + 400); d++) {
        var di = leadingVisualIndent(S.lines[d] || '');
        if (di >= 0 && di <= guideCol) { eLine = d - 1; break; }
        eLine = d;
      }
      return { col: guideCol, startLine: sLine, endLine: eLine };
    }

    function isScopeHeaderLine(lineStr) {
      var t = lineStr.trim();
      if (!t || /^(\/\/|--)/.test(t)) return false;
      if (/\{\s*(\/\/.*|--.*)?$/.test(t)) return true;
      if (/^(type\s+[A-Za-z0-9_]+|edit\b|item\[\d+\]|renderParms\b|viewmodel\b|mod\b|inputs\b|outputs\b|properties\b)/.test(t)) return true;
      if (/\bon\.[A-Za-z0-9_]+\s*\(/.test(t)) return true;
      if (/^(local\s+)?function\b/.test(t)) return true;
      if (/^(if|for|while)\b/.test(t) && !/\bend\s*$/.test(t)) return true;
      return false;
    }

    function updateStickyScopeHeader(firstVis) {
      if (!elStickyScope) return;
      if (firstVis <= 0 || S.wordWrap || (S.binaryMeta && S.binaryViewMode === 'hex')) {
        elStickyScope.hidden = true;
        return;
      }
      var refIndent = -1;
      for (var f = firstVis; f <= Math.min(S.lines.length - 1, firstVis + 12); f++) {
        var fi = leadingVisualIndent(S.lines[f] || '');
        if (fi >= 0) { refIndent = fi; break; }
      }
      if (refIndent <= 0) {
        elStickyScope.hidden = true;
        return;
      }
      var scopes = [];
      var needLess = refIndent;
      var minScan = Math.max(0, firstVis - 1200);
      for (var r = firstVis - 1; r >= minScan; r--) {
        var rl = S.lines[r] || '';
        var ind = leadingVisualIndent(rl);
        if (ind < 0 || ind >= needLess) continue;
        if (isScopeHeaderLine(rl)) {
          var chosenLine = r;
          if (rl.trim() === '{' && r + 1 < firstVis && /^\s*type\s+[A-Za-z0-9_]+/.test(S.lines[r + 1] || '')) {
            chosenLine = r + 1;
          }
          scopes.push(chosenLine);
          needLess = ind;
          if (ind === 0) break;
        }
      }
      if (!scopes.length) {
        elStickyScope.hidden = true;
        return;
      }
      scopes.reverse();
      if (scopes.length > 2) {
        scopes = [scopes[0], scopes[scopes.length - 1]];
      }
      var html = '';
      for (var i = 0; i < scopes.length; i++) {
        var sl = scopes[i];
        var toks = S.tokenCache[sl];
        if (!toks) {
          var pst = sl > 0 ? S.endStates[sl - 1] : 0;
          toks = S.tokenCache[sl] = lexLineByLang(S.lang, S.lines[sl], pst).tokens;
        }
        var phys1 = projToPhysLine0(sl) + 1;
        html += '<div class="ci-sticky-row" data-sticky-phys="' + phys1 + '" title="Jump to line ' + phys1 + '">' +
          '<span class="ci-sticky-num">' + phys1 + '</span>' +
          '<span class="ci-sticky-code">' + renderDecoratedLineHtml(S.lines[sl], toks, null) + '</span>' +
        '</div>';
      }
      elStickyScope.innerHTML = html;
      elStickyScope.hidden = false;
    }

    function renderMultiCursorLayer(rStart, rEnd) {
      if (!mcLayer) return;
      if (S.multiCursors.length <= 1) {
        if (mcLayer.innerHTML) mcLayer.innerHTML = '';
        return;
      }
      measureCharWidth();
      var cw = S.charWidth;
      var html = '';
      for (var i = 0; i < S.multiCursors.length; i++) {
        var c = S.multiCursors[i];
        var cStart = Math.min(c.anchor, c.head);
        var cEnd = Math.max(c.anchor, c.head);
        var headLC = offsetToLineCol(c.head);
        if (cEnd > cStart) {
          var sLC = offsetToLineCol(cStart);
          var eLC = offsetToLineCol(cEnd);
          var v0 = Math.max(rStart, sLC.line);
          var v1 = Math.min(rEnd, eLC.line);
          for (var v = v0; v <= v1; v++) {
            var lnStr = S.lines[v] || '';
            var colA = (v === sLC.line) ? sLC.col : 0;
            var colB = (v === eLC.line) ? eLC.col : lnStr.length;
            var vcA = visualColFromChar(lnStr, colA);
            var vcB = visualColFromChar(lnStr, colB);
            var wPx = Math.max(cw * 0.5, (vcB - vcA) * cw);
            html += '<div class="ci-extra-sel" style="top:' + ((v - rStart) * LINE_H) + 'px;left:' + (vcA * cw).toFixed(2) + 'px;width:' + wPx.toFixed(2) + 'px"></div>';
          }
        }
        if (headLC.line >= rStart && headLC.line <= rEnd) {
          var vcH = visualColFromChar(S.lines[headLC.line] || '', headLC.col);
          html += '<div class="ci-extra-caret" style="top:' + ((headLC.line - rStart) * LINE_H) + 'px;left:' + (vcH * cw).toFixed(2) + 'px"></div>';
        }
      }
      mcLayer.innerHTML = html;
    }

    function renderOverviewRuler() {
      if (!elOverviewRuler) return;
      var total = Math.max(1, S.lines.length);
      var seen = Object.create(null);
      var html = '';
      function addTick(line0, kind) {
        var clamped = Math.max(0, Math.min(total - 1, line0));
        var pct = total <= 1 ? 0 : Math.min(99, Math.max(0, Math.round((clamped / total) * 100)));
        var key = kind + ':' + pct;
        if (seen[key]) return;
        seen[key] = true;
        html += '<span class="ci-ruler-tick ' + kind + '" style="top:' + pct + '%"></span>';
      }
      for (var d = 0; d < S.mergedDiags.length; d++) {
        var dg = S.mergedDiags[d];
        var vln = physToProjLine0(Math.max(0, (dg.line || 1) - 1));
        if (dg.severity === 'error') addTick(vln, 'err');
        else if (dg.severity === 'warning') addTick(vln, 'warn');
      }
      if (findState.open && findState.matches.length > 0) {
        var step = Math.max(1, Math.floor(findState.matches.length / 120));
        for (var fm = 0; fm < findState.matches.length; fm += step) {
          addTick(offsetToLineCol(findState.matches[fm].start).line, 'find');
        }
      } else if (S.occLineTicks.length > 0) {
        for (var oi = 0; oi < S.occLineTicks.length; oi++) {
          addTick(S.occLineTicks[oi], 'find');
        }
      }
      if (S.multiCursors.length > 1) {
        for (var ci = 0; ci < S.multiCursors.length; ci++) {
          addTick(offsetToLineCol(S.multiCursors[ci].head).line, 'cursor');
        }
      } else {
        addTick(S.caretLine, 'cursor');
      }
      elOverviewRuler.innerHTML = html;
    }

    function pushFindAndOccSpansForLine(v, lineStr, extras) {
      var lineStartOff = S.lineOffsets[v];
      var lineEndOff = lineStartOff + lineStr.length;
      if (findState.open && findState.matches.length > 0 && lineStr.length > 0) {
        /* Binary search first match with end > lineStartOff */
        var arr = findState.matches;
        var lo = 0, hi = arr.length - 1, firstIdx = arr.length;
        while (lo <= hi) {
          var mid = (lo + hi) >>> 1;
          if (arr[mid].end > lineStartOff) { firstIdx = mid; hi = mid - 1; }
          else lo = mid + 1;
        }
        for (var mi = firstIdx; mi < arr.length; mi++) {
          var m = arr[mi];
          if (m.start >= lineEndOff) break;
          var rs = Math.max(0, m.start - lineStartOff);
          var re = Math.min(lineStr.length, m.end - lineStartOff);
          if (re > rs) {
            extras.push({ s: rs, e: re, cls: (mi === findState.idx) ? 'ci-find-active' : 'ci-find-hit' });
          }
        }
      } else if (S.activeOccWord && lineStr.length >= S.activeOccWord.length) {
        var w = S.activeOccWord;
        var wLen = w.length;
        var pos = lineStr.indexOf(w);
        while (pos !== -1) {
          var bOk = (pos === 0 || !isIdentChar(lineStr.charCodeAt(pos - 1)));
          var aOk = (pos + wLen >= lineStr.length || !isIdentChar(lineStr.charCodeAt(pos + wLen)));
          if (bOk && aOk) {
            extras.push({ s: pos, e: pos + wLen, cls: 'ci-occ-box' });
          }
          pos = lineStr.indexOf(w, pos + 1);
        }
      }
    }

    function renderVirtualViewport(force) {
      if (!ta || !hlSlice || !gutSlice) return;
      syncScrollbarInsets();

      var scrollTop = ta.scrollTop || 0;
      var scrollLeft = ta.scrollLeft || 0;
      var vpH = ta.clientHeight || 480;
      var totalLines = S.lines.length;

      var firstVis = Math.max(0, Math.floor((scrollTop - PAD_TOP) / LINE_H));
      var visCount = Math.ceil(vpH / LINE_H) + 1;
      var lastVis = Math.min(totalLines - 1, firstVis + visCount);

      updateStickyScopeHeader(firstVis);

      var needRebuild = force ||
        S.renderStart < 0 ||
        firstVis < S.renderStart + 4 ||
        lastVis > S.renderEnd - 4;

      if (needRebuild) {
        var rStart = Math.max(0, firstVis - OVERSCAN);
        var rEnd = Math.min(totalLines - 1, lastVis + OVERSCAN);
        S.renderStart = rStart;
        S.renderEnd = rEnd;

        var st = host.getState ? host.getState() : {};
        var bpList = (st.breakpoints && S.relPath && st.breakpoints[S.relPath]) ? st.breakpoints[S.relPath] : [];
        var isLua = (S.lang === 'lua');
        var activeGuide = computeActiveIndentScope();
        var cw = S.charWidth;

        var hlHtml = '';
        var gutHtml = '';
        var domCnt = 0;

        for (var v = rStart; v <= rEnd; v++) {
          domCnt++;
          var lineStr = S.lines[v];
          var toks = S.tokenCache[v];
          if (!toks) {
            var prevSt = v > 0 ? S.endStates[v - 1] : 0;
            var lx = lexLineByLang(S.lang, lineStr, prevSt);
            toks = S.tokenCache[v] = lx.tokens;
          }

          var phys1 = projToPhysLine0(v) + 1;
          var lineDiags = diagMapForProjectedLine(v);
          var extras = [];

          /* Inline Find & Word-Occurrence highlights */
          pushFindAndOccSpansForLine(v, lineStr, extras);

          /* Bracket / Lua block match boxes */
          if (S.matchPair) {
            for (var mp = 0; mp < 2; mp++) {
              if (S.matchPair[mp].line === v) {
                extras.push({ s: S.matchPair[mp].col, e: S.matchPair[mp].col + S.matchPair[mp].len, cls: 'ci-match-box' });
              }
            }
          }

          /* Ctrl+hover navigable link underline */
          if (S.ctrlHeld && S.ctrlHoverSpan && S.ctrlHoverSpan.line === v) {
            extras.push({ s: S.ctrlHoverSpan.s, e: S.ctrlHoverSpan.e, cls: 'ci-ctrl-link' });
          }

          /* Wavy diagnostic squiggles */
          var topSev = '';
          var hasFix = false;
          for (var di = 0; di < lineDiags.length; di++) {
            var dg = lineDiags[di];
            var sqCls = dg.severity === 'error' ? 'ci-squiggle-err' :
                        (dg.severity === 'warning' ? 'ci-squiggle-warn' : 'ci-squiggle-info');
            if (dg.severity === 'error') topSev = 'err';
            else if (dg.severity === 'warning' && topSev !== 'err') topSev = 'warn';
            else if (!topSev) topSev = 'info';
            if (dg.hasFix) hasFix = true;

            var ds = typeof dg.startCol === 'number' ? Math.max(0, dg.startCol - 1) : -1;
            var de = typeof dg.endCol === 'number' ? Math.min(lineStr.length, dg.endCol - 1) : -1;
            if (ds < 0 || de <= ds) {
              var trimLead = 0;
              while (trimLead < lineStr.length && lineStr.charCodeAt(trimLead) <= 32) trimLead++;
              ds = trimLead;
              de = lineStr.length;
            }
            if (de > ds) extras.push({ s: ds, e: de, cls: sqCls });
          }

          /* Subtle 1px vertical indent guides every 2 spaces */
          var guidesHtml = '';
          if (!S.wordWrap && !(S.binaryMeta && S.binaryViewMode === 'hex')) {
            var effInd = effectiveLineIndent(v);
            for (var gCol = 0; gCol < effInd && gCol <= 32; gCol += 2) {
              var isActG = activeGuide && activeGuide.col === gCol && v >= activeGuide.startLine && v <= activeGuide.endLine;
              guidesHtml += '<span class="ci-indent-guide' + (isActG ? ' active' : '') + '" style="left:' + (gCol * cw).toFixed(2) + 'px"></span>';
            }
          }

          var lineClasses = 'ci-line';
          if (v === S.caretLine) lineClasses += ' ci-active-line';
          if (v === S.flashLine) lineClasses += ' ci-flash-line';
          hlHtml += '<div class="' + lineClasses + '" data-vline="' + v + '">' +
                    guidesHtml +
                    renderDecoratedLineHtml(lineStr, toks, extras) + '</div>';

          /* 4-Slot Interactive Gutter Row */
          var hasBp = isLua && bpList.indexOf(phys1) >= 0;
          var slotACls = 'ci-slot-a';
          var slotAHtml = '';
          var slotATitle = isLua ? 'Toggle Lua breakpoint (F9)' : '';
          if (hasBp) {
            slotAHtml = '<span class="ci-bp-dot"></span>';
          } else if (hasFix) {
            slotACls += ' ci-diag-fix';
            slotAHtml = iconSvg('sparkles');
            slotATitle = 'Quick Fix available (Ctrl+.)';
          } else if (topSev === 'err') {
            slotACls += ' ci-diag-err';
            slotAHtml = iconSvg('triangle-alert');
            slotATitle = lineDiags[0] ? lineDiags[0].message : 'Error';
          } else if (topSev === 'warn') {
            slotACls += ' ci-diag-warn';
            slotAHtml = iconSvg('triangle-alert');
            slotATitle = lineDiags[0] ? lineDiags[0].message : 'Warning';
          } else if (topSev === 'info') {
            slotACls += ' ci-diag-info';
            slotAHtml = iconSvg('circle-info');
            slotATitle = lineDiags[0] ? lineDiags[0].message : 'Note';
          }

          /* Slot C: -- @df:node <id> visual-node jump badge */
          var nodeMatch = lineStr.match(/@df:(node|state|section|brush)\s+([A-Za-z0-9_.\-]+)/);
          var slotCHtml = '';
          var slotCCls = 'ci-slot-c';
          var slotCAttr = '';
          if (nodeMatch) {
            slotCCls += ' ci-has-node';
            slotCAttr = ' data-df-node="' + esc(nodeMatch[2]) + '" data-df-kind="' + esc(nodeMatch[1]) + '" title="Jump to visual node ' + esc(nodeMatch[2]) + '"';
            slotCHtml = iconSvg('workflow');
          }

          /* Slot D: collapsible block fold chevron */
          var foldedObj = findFoldOnProjectedLine(v);
          var canFold = !!foldedObj || (findFoldableBlockEnd(v) > v);
          var slotDCls = 'ci-slot-d' + (canFold ? ' ci-can-fold' : '') + (foldedObj ? ' ci-is-folded' : '');
          var slotDHtml = canFold ? iconSvg(foldedObj ? 'chevron-right' : 'chevron-down') : '';

          var gutRowCls = 'ci-gut-row' + (v === S.caretLine ? ' ci-gut-active' : '') + (isLua ? ' ci-lua-row' : '');
          gutHtml += '<div class="' + gutRowCls + '" data-vline="' + v + '" data-phys="' + phys1 + '">' +
            '<span class="' + slotACls + '" data-slot="a"' + (hasFix ? ' data-has-fix="1"' : '') +
              (slotATitle ? ' title="' + esc(slotATitle) + '"' : '') + '>' + slotAHtml + '</span>' +
            '<span class="ci-slot-b">' + phys1 + '</span>' +
            '<span class="' + slotCCls + '" data-slot="c"' + slotCAttr + '>' + slotCHtml + '</span>' +
            '<span class="' + slotDCls + '" data-slot="d"' + (canFold ? ' title="Toggle block fold"' : '') + '>' + slotDHtml + '</span>' +
            '</div>';
        }

        hlLinesHost.innerHTML = hlHtml;
        gutSlice.innerHTML = gutHtml;
        renderMultiCursorLayer(rStart, rEnd);
        renderOverviewRuler();
        S.renderedDomLines = domCnt;
      }

      /* Synchronous subpixel scroll mirror (zero requestAnimationFrame lag) */
      var yOff = PAD_TOP + S.renderStart * LINE_H - scrollTop;
      var xOff = PAD_LEFT - scrollLeft;
      hlSlice.style.transform = 'translate(' + xOff + 'px, ' + yOff + 'px)';
      gutSlice.style.transform = 'translateY(' + yOff + 'px)';
    }

    /* ---------------------------------------------------------------------
     * Tier-A Fast Client Linter + Tier-B 7-Layer Verify Diagnostic Merger
     * --------------------------------------------------------------------- */
    function inferActiveDeclFieldSet() {
      var valid = Object.create(null);
      var baseKeys = [
        'type', 'name', 'inherit', 'class', 'edit', 'standin', 'toybox', 'icon', 'script',
        'description', 'model', 'mesh', 'skeleton', 'material', 'collision', 'scale', 'health',
        'renderParms', 'renderModels', 'parm', 'value', 'renderProg', 'stageprogram', 'alphatest',
        'twosided', 'color2', 'baseglow', 'bindInfo', 'bindParent', 'bindToJoint', 'bindToTag',
        'flags', 'actorConstants', 'actorEditable', 'aimPointJoints', 'radiusDamageJoints',
        'expandInheritance', 'poolCount', 'poolGranularity', 'networkReplicated', 'disableAIPooling',
        'renderModelInfo', 'clipModelInfo', 'monsterType', 'num', 'events', 'duration', 'bounds',
        'renderMemoryKB', 'collisionMemoryKB'
      ];
      var i;
      for (i = 0; i < baseKeys.length; i++) valid[baseKeys[i]] = true;

      /* Detect `type <archetype>` in first 30 lines */
      var maxHeader = Math.min(S.lines.length, 30);
      for (i = 0; i < maxHeader; i++) {
        var m = S.lines[i].match(/^\s*type\s+([a-zA-Z0-9_]+)/);
        if (m && ARCHETYPE_MAP[m[1]]) {
          var ak = ARCHETYPE_MAP[m[1]].keys || [];
          for (var j = 0; j < ak.length; j++) valid[ak[j]] = true;
          var sb = ARCHETYPE_MAP[m[1]].subBlocks || [];
          for (var sj = 0; sj < sb.length; sj++) valid[sb[sj]] = true;
        }
      }

      /* Folder-specific decl fields */
      var pLow = S.relPath.toLowerCase();
      Object.keys(DECL_FOLDER_FIELDS).forEach(function (folder) {
        if (pLow.indexOf(folder) !== -1) {
          DECL_FOLDER_FIELDS[folder].forEach(function (fk) { valid[fk] = true; });
        }
      });

      /* Harvest DECL_SCHEMA struct/class member names if loaded */
      if (typeof DECL_SCHEMA === 'object' && DECL_SCHEMA && DECL_SCHEMA.structs) {
        for (i = 0; i < maxHeader; i++) {
          var cm = S.lines[i].match(/\bclass\s*=\s*"([A-Za-z0-9_]+)"/);
          if (cm && DECL_SCHEMA.classes && DECL_SCHEMA.classes[cm[1]]) {
            var curCls = cm[1];
            var guard = 0;
            while (curCls && guard++ < 12) {
              var cdef = DECL_SCHEMA.classes[curCls];
              if (!cdef) break;
              var stDef = cdef.edit ? DECL_SCHEMA.structs[cdef.edit] : null;
              if (stDef && Array.isArray(stDef.fields)) {
                for (var sf = 0; sf < stDef.fields.length; sf++) {
                  var fn = stDef.fields[sf].name || stDef.fields[sf][0];
                  if (fn) valid[fn] = true;
                }
              }
              curCls = cdef.base;
            }
          }
        }
      }
      return valid;
    }

    function runClientFastLint() {
      var diags = [];
      var canon = getCanonicalText();
      var lines = canon.split('\n');
      var maxCheck = Math.min(lines.length, 4000);

      if (S.lang === 'lua') {
        /* 1. Missing `api = 1` in scripts/*.lua (excluding scripts/lib/*.lua modules if desired, or warning) */
        var hasApi1 = false;
        for (var h = 0; h < Math.min(lines.length, 25); h++) {
          if (/^\s*api\s*=\s*1\b/.test(lines[h])) { hasApi1 = true; break; }
        }
        if (!hasApi1 && /^scripts\//i.test(S.relPath) && !/^scripts\/lib\//i.test(S.relPath)) {
          diags.push({
            severity: 'error',
            code: 'CI_LUA_MISSING_API1',
            line: 1,
            startCol: 1,
            endCol: Math.max(2, lines[0].length + 1),
            message: 'Snapmap+ Lua scripts require `api = 1` at the top of the file.',
            hasFix: true,
            fix: { kind: 'prepend_text', replacement: 'api = 1\n', summary: 'Insert `api = 1` header at line 1' }
          });
        }

        /* 2. Co-op realm violation: calling SERVER-only API inside a CLIENT hook (on.hud_draw / on.client_tick) */
        var inClientHook = '';
        var fnDepth = 0;
        for (var li = 0; li < maxCheck; li++) {
          var raw = lines[li];
          var code = raw.replace(/--.*$/, '');
          var hm = code.match(/\bon\.([a-zA-Z0-9_]+)\s*\(\s*function\b/);
          if (hm && CLIENT_ONLY_HOOKS[hm[1]]) {
            inClientHook = hm[1];
            fnDepth = 1;
            continue;
          }
          if (inClientHook) {
            var opens = code.match(/\b(function|if|for|while|repeat)\b/g);
            var closes = code.match(/\b(end|until)\b/g);
            if (opens) fnDepth += opens.length;
            if (closes) fnDepth -= closes.length;
            if (fnDepth <= 0) { inClientHook = ''; continue; }

            var callM = code.match(/\b([a-zA-Z_][a-zA-Z0-9_]*)\.([a-zA-Z_][a-zA-Z0-9_]*)\s*\(/);
            if (callM && LUA_API_TABLES[callM[1]]) {
              var tbl = LUA_API_TABLES[callM[1]].members;
              for (var mi = 0; mi < tbl.length; mi++) {
                if (tbl[mi].name === callM[2] && tbl[mi].realm === 'SERVER') {
                  var colIdx = raw.indexOf(callM[1] + '.' + callM[2]);
                  diags.push({
                    severity: 'warning',
                    code: 'CI_COOP_HOST_ONLY_IN_CLIENT',
                    line: li + 1,
                    startCol: colIdx >= 0 ? colIdx + 1 : 1,
                    endCol: colIdx >= 0 ? colIdx + callM[1].length + callM[2].length + 2 : raw.length + 1,
                    message: 'Host-only SERVER call `' + callM[1] + '.' + callM[2] + '` inside client hook `on.' + inClientHook + '`. Guard with `net.is_host()` or send via `net.send_to_host`.',
                    hasFix: true,
                    fix: {
                      kind: 'wrap_line_host_guard',
                      line: li + 1,
                      summary: 'Guard call with `if net.is_host() then ... end`'
                    }
                  });
                }
              }
            }
          }
        }
      } else if (S.lang === 'decl') {
        var validFields = inferActiveDeclFieldSet();
        var validKeysList = Object.keys(validFields);
        var braceBalance = 0;
        var lastOpenBraceLine = 1;

        for (var dl = 0; dl < maxCheck; dl++) {
          var dline = lines[dl];
          var noCmt = dline.replace(/\/\/.*$/, '');

          /* Check unknown `type <archetype>` (only after bootstrap archetypes hydrate) */
          var tm = noCmt.match(/^\s*type\s+([a-zA-Z0-9_]+)\s*$/);
          if (tm && ARCHETYPES.length > 0 && !ARCHETYPE_MAP[tm[1]]) {
            var bestArch = '';
            var bestDist = 3;
            for (var ai = 0; ai < ARCHETYPES.length; ai++) {
              var dist = levenshtein(tm[1], ARCHETYPES[ai].id);
              if (dist < bestDist) { bestDist = dist; bestArch = ARCHETYPES[ai].id; }
            }
            var tCol = dline.indexOf(tm[1]);
            diags.push({
              severity: 'error',
              code: 'CI_DECL_UNKNOWN_ARCHETYPE',
              line: dl + 1,
              startCol: tCol + 1,
              endCol: tCol + tm[1].length + 1,
              message: 'Unknown Rule-46 / Frontier archetype `' + tm[1] + '`' + (bestArch ? ' (did you mean `' + bestArch + '`?)' : '.'),
              hasFix: !!bestArch,
              fix: bestArch ? {
                kind: 'replace_range',
                line: dl + 1,
                startCol: tCol + 1,
                endCol: tCol + tm[1].length + 1,
                replacement: bestArch,
                summary: 'Replace `' + tm[1] + '` with `' + bestArch + '`'
              } : null
            });
          }

          /* Check Levenshtein <= 2 field typos (e.g. damgeDecl -> damageDecl, standni -> standin) */
          var fm = noCmt.match(/^\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*(?:=|\s+"|\s+[0-9\-])/);
          if (fm && fm[1] !== 'type' && fm[1] !== 'item' && !validFields[fm[1]]) {
            var bestKey = '';
            var bestKDist = 3;
            for (var vk = 0; vk < validKeysList.length; vk++) {
              var kd = levenshtein(fm[1], validKeysList[vk]);
              if (kd > 0 && kd <= 2 && kd < bestKDist) {
                bestKDist = kd;
                bestKey = validKeysList[vk];
              }
            }
            if (bestKey) {
              var fCol = dline.indexOf(fm[1]);
              diags.push({
                severity: 'warning',
                code: 'CI_DECL_FIELD_TYPO',
                line: dl + 1,
                startCol: fCol + 1,
                endCol: fCol + fm[1].length + 1,
                message: 'Possible field typo `' + fm[1] + '` (did you mean `' + bestKey + '`?).',
                hasFix: true,
                fix: {
                  kind: 'replace_range',
                  line: dl + 1,
                  startCol: fCol + 1,
                  endCol: fCol + fm[1].length + 1,
                  replacement: bestKey,
                  summary: 'Change `' + fm[1] + '` to `' + bestKey + '`'
                }
              });
            }
          }

          /* Client-side instant `parm = "..."` check inside renderParms item blocks */
          var pm = noCmt.match(/\bparm\s*=\s*"([^"]*)"/);
          if (pm) {
            var pVal = pm[1].trim();
            var pLowVal = pVal.toLowerCase();
            if (!pVal || (RENDER_PARMS.length >= 200 && !RENDER_PARM_MAP[pLowVal])) {
              var qIdx = dline.indexOf('"' + pm[1] + '"');
              var pStart1 = qIdx >= 0 ? qIdx + 2 : 1;
              var pEnd1 = qIdx >= 0 ? qIdx + 2 + pm[1].length : (dline.length + 1);
              var bestParm = !pVal ? 'color2' : '';
              if (pVal) {
                var bestPD = 3;
                for (var rpi = 0; rpi < RENDER_PARMS.length; rpi++) {
                  var pd = levenshtein(pLowVal, RENDER_PARMS[rpi].name.toLowerCase());
                  if (pd < bestPD) { bestPD = pd; bestParm = RENDER_PARMS[rpi].name; }
                }
              }
              diags.push({
                severity: 'error',
                code: 'CI_DECL_NULL_RENDERPARM',
                line: dl + 1,
                startCol: pStart1,
                endCol: pEnd1,
                message: 'Play crash: empty or unknown renderParm \'' + pVal + '\' resolves to NULL and crashes idDeclRenderParm::ParseValue on Play' +
                  (bestParm ? '; did you mean \'' + bestParm + '\'?' : '.'),
                hasFix: !!bestParm,
                fix: bestParm ? {
                  kind: 'replace_range',
                  line: dl + 1,
                  startCol: pStart1,
                  endCol: pEnd1,
                  replacement: bestParm,
                  summary: 'Use renderParm \'' + bestParm + '\''
                } : null
              });
            }
          }

          /* Brace & quote balance check */
          var inQ = false;
          for (var c = 0; c < noCmt.length; c++) {
            var ch = noCmt.charCodeAt(c);
            if (ch === 34 && (c === 0 || noCmt.charCodeAt(c - 1) !== 92)) inQ = !inQ;
            else if (!inQ && ch === 123) { braceBalance++; lastOpenBraceLine = dl + 1; }
            else if (!inQ && ch === 125) braceBalance--;
          }
          if (inQ) {
            diags.push({
              severity: 'error',
              code: 'CI_UNCLOSED_STRING',
              line: dl + 1,
              startCol: 1,
              endCol: dline.length + 1,
              message: 'Unclosed string quote on line ' + (dl + 1) + '.',
              hasFix: false
            });
          }
        }
        if (braceBalance > 0 && lines.length <= 4000) {
          diags.push({
            severity: 'error',
            code: 'CI_UNCLOSED_BRACE',
            line: lastOpenBraceLine,
            startCol: 1,
            endCol: lines[lastOpenBraceLine - 1].length + 1,
            message: 'Unclosed `{` block (missing ' + braceBalance + ' closing `}`).',
            hasFix: false
          });
        }
      }

      S.fastDiags = diags;
      rebuildMergedDiagnostics();
    }

    function rebuildMergedDiagnostics() {
      var merged = [];
      var seen = Object.create(null);
      var authoritativeLineCode = Object.create(null);
      function addList(arr, source) {
        if (!Array.isArray(arr)) return;
        for (var i = 0; i < arr.length; i++) {
          var d = arr[i];
          if (source === 'verify' && d.file) {
            var df = String(d.file).replace(/\\/g, '/').toLowerCase();
            var cur = S.relPath.toLowerCase();
            if (df !== cur) continue;
          }
          var lnNum = d.line || 1;
          var codeStr = d.code || '';
          var lcKey = lnNum + '|' + codeStr;
          if (source === 'client' && codeStr && authoritativeLineCode[lcKey]) continue;
          var key = lcKey + '|' + (d.message || '');
          if (seen[key]) continue;
          seen[key] = true;
          if (source !== 'client' && codeStr) authoritativeLineCode[lcKey] = true;
          merged.push({
            severity: d.severity || 'warning',
            code: codeStr,
            layer: d.layer || 2,
            line: lnNum,
            startCol: d.startCol,
            endCol: d.endCol,
            message: d.message || '',
            hasFix: !!d.hasFix,
            fix: d.fix || null,
            verifyDiagIndex: (source === 'verify' && typeof d.index === 'number') ? d.index : -1
          });
        }
      }
      addList(S.verifyDiags, 'verify');
      addList(S.backendFastDiags, 'backend');
      addList(S.fastDiags, 'client');
      S.mergedDiags = merged;
      renderVirtualViewport(true);
      if (host.onDiagnosticsChange) host.onDiagnosticsChange(merged);
    }

    function scheduleFastLint() {
      if (S.lintTimer) clearTimeout(S.lintTimer);
      S.lintTimer = setTimeout(function () {
        runClientFastLint();
        if (S.relPath && S.editable) {
          var reqId = ++S.reqSeq;
          S.activeLintReqId = reqId;
          post({ cmd: 'codeIntelLintFast', reqId: reqId, relPath: S.relPath, text: getCanonicalText() });
        }
      }, 110);
    }

    /* ---------------------------------------------------------------------
     * Context-Aware Autocomplete Engine (Client + C++ Backend Merger)
     * --------------------------------------------------------------------- */
    function inferLuaReceiverType(varName, upToLine0) {
      if (LUA_API_TABLES[varName]) return { kind: 'namespace', id: varName };
      var startScan = Math.max(0, upToLine0 - 250);
      for (var i = upToLine0; i >= startScan; i--) {
        var ln = S.lines[i] || '';
        /* 1. LuaLS ---@type or ---@param <varName> <Kind> */
        var pm = ln.match(new RegExp('---@param\\s+' + varName + '\\s+([A-Za-z0-9_]+)'));
        if (pm && HANDLE_PARENTS[pm[1]]) return { kind: 'handle', id: pm[1] };
        if (i > 0) {
          var tm = (S.lines[i - 1] || '').match(/---@type\s+([A-Za-z0-9_]+)/);
          if (tm && ln.indexOf('local ' + varName) !== -1 && HANDLE_PARENTS[tm[1]]) {
            return { kind: 'handle', id: tm[1] };
          }
        }
        /* 2. local <varName> = require("kit") */
        var rm = ln.match(new RegExp('\\blocal\\s+' + varName + '\\s*=\\s*require\\s*\\(\\s*["\']([^"\']+)["\']'));
        if (rm) {
          var kitName = rm[1].slice(rm[1].lastIndexOf('/') + 1).replace(/\.lua$/i, '');
          if (LUA_API_TABLES[kitName]) return { kind: 'namespace', id: kitName };
        }
        /* 3. Constructor return inference */
        var em = ln.match(new RegExp('\\blocal\\s+' + varName + '\\s*=\\s*([a-zA-Z0-9_.]+)\\s*\\('));
        if (em) {
          var fn = em[1];
          if (fn === 'entity.spawn' || fn === 'entity.find_by_name') return { kind: 'handle', id: 'Entity' };
          if (fn === 'player.get' || fn === 'player.local_player') return { kind: 'handle', id: 'Player' };
          if (fn === 'bot.add') return { kind: 'handle', id: 'AI' };
          if (fn === 'audio.play') return { kind: 'handle', id: 'Sound' };
          if (fn === 'weapon.spawn_projectile') return { kind: 'handle', id: 'Projectile' };
        }
        /* 4. Enclosing on.<hook>(function(a, b, c) parameter index */
        var hm = ln.match(/\bon\.([a-zA-Z0-9_]+)\s*\(\s*function\s*\(([^)]*)\)/);
        if (hm && HOOK_PARAM_TYPES[hm[1]]) {
          var plist = hm[2].split(',');
          for (var pi = 0; pi < plist.length; pi++) {
            if (plist[pi].trim() === varName && HOOK_PARAM_TYPES[hm[1]][pi]) {
              return { kind: 'handle', id: HOOK_PARAM_TYPES[hm[1]][pi] };
            }
          }
        }
      }
      /* Tier 3 idiomatic Snapmap+ variable conventions */
      if (varName === 'ply' || varName === 'plr') return { kind: 'handle', id: 'Player' };
      if (varName === 'ai' || varName === 'mon') return { kind: 'handle', id: 'AI' };
      if (varName === 'act' || varName === 'victim') return { kind: 'handle', id: 'Actor' };
      if (varName === 'ent' || varName === 'e' || varName === 'target') return { kind: 'handle', id: 'Entity' };
      if (varName === 'snd') return { kind: 'handle', id: 'Sound' };
      if (varName === 'parms' || varName === 'dmg') return { kind: 'handle', id: 'DamageView' };
      return null;
    }

    function detectEnclosingClientHook(upToLine0) {
      var inHook = '';
      var depth = 0;
      var maxL = Math.min(S.lines.length - 1, upToLine0);
      for (var i = 0; i <= maxL; i++) {
        var code = (S.lines[i] || '').replace(/--.*$/, '');
        var hm = code.match(/\bon\.([a-zA-Z0-9_]+)\s*\(\s*function\b/);
        if (hm && CLIENT_ONLY_HOOKS[hm[1]]) {
          inHook = hm[1];
          depth = 1;
          var closesSame = code.match(/\b(end|until)\b/g);
          if (closesSame) depth -= closesSame.length;
          if (depth <= 0) inHook = '';
          continue;
        }
        if (inHook) {
          var opens = code.match(/\b(function|if|for|while|repeat)\b/g);
          var closes = code.match(/\b(end|until)\b/g);
          if (opens) depth += opens.length;
          if (closes) depth -= closes.length;
          if (depth <= 0) inHook = '';
        }
      }
      return inHook;
    }

    function inspectDeclRenderParmsScope(line0, col0) {
      var stack = [];
      var lastKey = '';
      var startL = Math.max(0, line0 - 200);
      for (var li = startL; li <= line0; li++) {
        var seg = (li === line0) ? (S.lines[li] || '').slice(0, col0) : (S.lines[li] || '');
        var noCmt = seg.replace(/\/\/.*$/, '');
        var inQ = false;
        for (var ci = 0; ci < noCmt.length; ci++) {
          var cc = noCmt.charCodeAt(ci);
          if (cc === 34 && (ci === 0 || noCmt.charCodeAt(ci - 1) !== 92)) { inQ = !inQ; continue; }
          if (inQ) continue;
          if (isIdentStart(cc)) {
            var je = ci + 1;
            while (je < noCmt.length && (isIdentChar(noCmt.charCodeAt(je)) || noCmt.charCodeAt(je) === 91 || noCmt.charCodeAt(je) === 93)) je++;
            if (!lastKey) lastKey = noCmt.slice(ci, je);
            ci = je - 1;
          } else if (cc === 59) {
            lastKey = '';
          } else if (cc === 123) {
            stack.push(lastKey);
            lastKey = '';
          } else if (cc === 125) {
            if (stack.length) stack.pop();
            lastKey = '';
          }
        }
      }
      var top = stack.length ? stack[stack.length - 1] : '';
      var parent = stack.length >= 2 ? stack[stack.length - 2] : '';
      var inRpContainer = /^renderParms$/i.test(top);
      var inRpItem = /^renderParms$/i.test(parent) && /^item\[/i.test(top);
      var sibParm = '';
      if (inRpItem) {
        for (var s = Math.max(0, line0 - 6); s <= Math.min(S.lines.length - 1, line0 + 6); s++) {
          var pm = (S.lines[s] || '').match(/\bparm\s*=\s*"([^"]+)"/);
          if (pm) { sibParm = pm[1].trim(); break; }
        }
      }
      return { inContainer: inRpContainer, inItem: inRpItem, siblingParm: sibParm };
    }

    function buildClientCompletions(line0, col0) {
      var ln = S.lines[line0] || '';
      var before = ln.slice(0, col0);
      var items = [];
      var st = host.getState ? host.getState() : {};
      var modFiles = st.files || [];
      var stockList = (st.stockItems && st.stockItems.length) ? st.stockItems : STOCK_ASSET_FALLBACKS;
      var rpScope = (S.lang === 'decl') ? inspectDeclRenderParmsScope(line0, col0) : null;

      /* Check if cursor is inside a quoted string `"<prefix>` */
      var quoteCount = 0;
      var lastQuoteIdx = -1;
      for (var qi = 0; qi < before.length; qi++) {
        if (before.charCodeAt(qi) === 34 && (qi === 0 || before.charCodeAt(qi - 1) !== 92)) {
          quoteCount++;
          lastQuoteIdx = qi;
        }
      }
      if ((quoteCount & 1) === 1 && lastQuoteIdx >= 0) {
        var strPrefix = before.slice(lastQuoteIdx + 1);
        var beforeQuote = before.slice(0, lastQuoteIdx).trim();

        /* Decl `renderParms { item[k] { parm = "|"; value = "|"; } }` instant client completions */
        if (S.lang === 'decl' && rpScope && rpScope.inItem) {
          if (/\bparm\s*=\s*$/i.test(beforeQuote)) {
            for (var rpi = 0; rpi < RENDER_PARMS.length; rpi++) {
              var rp = RENDER_PARMS[rpi];
              items.push({
                label: rp.name,
                insertText: rp.name,
                kind: 'property',
                tone: 'teal',
                icon: 'sliders',
                detail: rp.kind + ' (default: ' + rp.defVal + ')',
                badge: rp.kind,
                doc: 'DOOM 2016 idDeclRenderParm (' + rp.kind + '), default: ' + rp.defVal
              });
            }
            return {
              prefix: strPrefix,
              startCol0: lastQuoteIdx + 1,
              endCol0: col0,
              items: rankAndTrimItems(strPrefix, items, 40)
            };
          }
          if (/\bvalue\s*=\s*$/i.test(beforeQuote)) {
            var rpMeta = rpScope.siblingParm ? RENDER_PARM_MAP[rpScope.siblingParm.toLowerCase()] : null;
            if (!rpMeta || rpMeta.kind === 'Vec4') {
              var defTuple = (rpMeta && rpMeta.defVal && rpMeta.defVal.charAt(0) === '{') ? rpMeta.defVal : '{ 0, 0, 0, 0 }';
              items.push({
                label: defTuple, insertText: defTuple, kind: 'value', tone: 'teal', icon: 'braces',
                detail: (rpMeta ? rpMeta.name : 'Vec4') + ' default', badge: 'Vec4',
                doc: 'DOOM 2016 Vec4 renderParm tuple `{ x, y, z, w }`.'
              });
              if (defTuple !== '{ 0, 0, 0, 0 }') {
                items.push({
                  label: '{ 0, 0, 0, 0 }', insertText: '{ 0, 0, 0, 0 }', kind: 'value', tone: 'blue', icon: 'braces',
                  detail: 'Vec4 zero tuple', badge: 'Vec4', doc: 'Zeroed 4-component Vec4 tuple.'
                });
              }
              if (defTuple !== '{ 1, 1, 1, 1 }') {
                items.push({
                  label: '{ 1, 1, 1, 1 }', insertText: '{ 1, 1, 1, 1 }', kind: 'value', tone: 'blue', icon: 'braces',
                  detail: 'Vec4 unit tuple', badge: 'Vec4', doc: 'Unit 4-component Vec4 tuple.'
                });
              }
              if (rpMeta && rpMeta.kind === 'Vec4') {
                return {
                  prefix: strPrefix,
                  startCol0: lastQuoteIdx + 1,
                  endCol0: col0,
                  items: rankAndTrimItems(strPrefix, items, 40)
                };
              }
            } else if (rpMeta && rpMeta.defVal) {
              items.push({
                label: rpMeta.defVal, insertText: rpMeta.defVal, kind: 'asset', tone: 'teal', icon: 'image',
                detail: rpMeta.name + ' default (' + rpMeta.kind + ')', badge: rpMeta.kind,
                doc: 'Default resource for renderParm `' + rpMeta.name + '`.'
              });
            }
          }
        }

        /* Rig joint / socket / tag completion when key mentions joint, tag, submesh, or clip */
        if (/(joint|tag|socket|attach|submesh|bone)/i.test(beforeQuote)) {
          var rigPool = S.rigSymbols.joints.length
            ? S.rigSymbols.joints.map(function (j) { return { label: j, detail: 'active .md6 joint', doc: 'Skeleton bone from active rig.' }; })
            : DEFAULT_RIG_JOINTS;
          for (var rj = 0; rj < rigPool.length; rj++) {
            items.push({
              label: rigPool[rj].label,
              insertText: rigPool[rj].label,
              kind: 'joint',
              tone: 'blue',
              icon: 'bone',
              detail: rigPool[rj].detail,
              badge: 'RIG',
              doc: rigPool[rj].doc
            });
          }
        }

        /* status_effect cppClass completion */
        if (/cppClass/i.test(beforeQuote)) {
          STATUS_EFFECT_CLASSES.forEach(function (clsName) {
            items.push({
              label: clsName, insertText: clsName, kind: 'class', tone: 'gold', icon: 'zap',
              detail: 'C++ idStatusEffect', doc: 'Shipped DOOM (2016) C++ status effect class.'
            });
          });
        }

        /* .map classname completion */
        if (S.lang === 'map' && /"classname"\s*$/.test(beforeQuote)) {
          MAP_CLASSNAMES.forEach(function (mc) {
            items.push({
              label: mc.id, insertText: mc.id, kind: 'entity', tone: 'module', icon: 'layers',
              detail: 'SnapmapPlus.fgd', doc: mc.doc
            });
          });
        }

        /* Mod files ([MOD]) + Stock assets ([STOCK]) */
        for (var mf = 0; mf < modFiles.length; mf++) {
          var mp = modFiles[mf].path;
          if (/^\.studio\/(local|ledger)\//.test(mp)) continue;
          var vis = host.ws && host.ws.fileVisual ? host.ws.fileVisual(mp, modFiles[mf].category) : { icon: 'file', tone: 'green' };
          items.push({
            label: mp,
            insertText: S.lang === 'lua' && /require\s*\($/.test(beforeQuote) ? mp.replace(/^scripts\//, '').replace(/\.lua$/i, '') : mp,
            kind: 'asset',
            tone: vis.tone,
            icon: vis.icon,
            detail: 'Mod file',
            badge: 'MOD',
            doc: 'Workspace file `' + mp + '` in active mod.'
          });
        }
        var maxStock = Math.min(stockList.length, 160);
        for (var si = 0; si < maxStock; si++) {
          var sp = stockList[si];
          items.push({
            label: sp, insertText: sp, kind: 'stock_asset', tone: 'violet', icon: 'package',
            detail: 'Stock archive', badge: 'STOCK',
            doc: 'DOOM (2016) stock archive resource `' + sp + '`.'
          });
        }

        return {
          prefix: strPrefix,
          startCol0: lastQuoteIdx + 1,
          endCol0: col0,
          items: rankAndTrimItems(strPrefix, items, 40)
        };
      }

      /* Identifier prefix before cursor */
      var pStart = col0;
      while (pStart > 0 && isIdentChar(before.charCodeAt(pStart - 1))) pStart--;
      var prefix = before.slice(pStart, col0);
      var lead = before.slice(0, pStart);

      /* --- A. Lua Completions --- */
      if (S.lang === 'lua') {
        var clientHook = detectEnclosingClientHook(line0);
        var recvM = lead.match(/([a-zA-Z_][a-zA-Z0-9_]*)([.:])$/);
        if (recvM) {
          var recvName = recvM[1];
          var sep = recvM[2];
          var inferred = inferLuaReceiverType(recvName, line0);
          if (sep === '.' && inferred && inferred.kind === 'namespace' && LUA_API_TABLES[inferred.id]) {
            var nsObj = LUA_API_TABLES[inferred.id];
            nsObj.members.forEach(function (m) {
              var hostWarn = (clientHook && m.realm === 'SERVER');
              items.push({
                label: m.name,
                insertText: m.name,
                kind: 'function',
                tone: nsObj.tone,
                icon: nsObj.icon,
                detail: m.sig,
                realm: m.realm,
                hostWarn: hostWarn,
                doc: m.doc + (hostWarn ? '\n[Host-Only Warning]: Inside client hook `on.' + clientHook + '`. Use `net.send_to_host` or guard with `net.is_host()`.' : '')
              });
            });
          } else if (sep === ':' || (inferred && inferred.kind === 'handle')) {
            var chain = (inferred && inferred.kind === 'handle' && HANDLE_PARENTS[inferred.id])
              ? HANDLE_PARENTS[inferred.id]
              : ['Player', 'AI', 'Actor', 'Entity', 'Sound', 'DamageView'];
            var seenM = Object.create(null);
            chain.forEach(function (hk) {
              (HANDLE_METHODS[hk] || []).forEach(function (m) {
                if (seenM[m.name]) return;
                seenM[m.name] = true;
                var hw = (clientHook && m.realm === 'SERVER');
                items.push({
                  label: m.name,
                  insertText: m.name,
                  kind: 'method',
                  tone: 'blue',
                  icon: 'braces',
                  detail: hk + ' -> ' + m.ret,
                  realm: m.realm,
                  hostWarn: hw,
                  doc: m.sig + ' -- ' + m.doc
                });
              });
            });
          }
          return {
            prefix: prefix,
            startCol0: pStart,
            endCol0: col0,
            items: rankAndTrimItems(prefix, items, 40)
          };
        }

        /* Top-level Lua namespaces, kits, and keywords */
        Object.keys(LUA_API_TABLES).forEach(function (ns) {
          var t = LUA_API_TABLES[ns];
          items.push({
            label: ns, insertText: ns, kind: 'namespace', tone: t.tone, icon: t.icon,
            detail: 'SDK / Engine module', realm: 'SHARED', doc: t.doc
          });
        });
        ['api = 1', 'local ', 'function ', 'return ', 'require("playable")', 'if net.is_host() then\n  \nend'].forEach(function (kw) {
          var cleanLbl = kw.trim().split(/\s+/)[0];
          items.push({
            label: kw.indexOf('(') !== -1 || kw.indexOf('=') !== -1 ? kw.replace(/\n/g, ' ') : cleanLbl,
            insertText: kw,
            kind: 'keyword',
            tone: 'violet',
            icon: 'terminal',
            detail: 'Lua 5.4',
            doc: 'Lua 5.4 statement or Snapmap+ idiom.'
          });
        });
        return {
          prefix: prefix,
          startCol0: pStart,
          endCol0: col0,
          items: rankAndTrimItems(prefix, items, 40)
        };
      }

      /* --- B. Decl Completions --- */
      if (S.lang === 'decl') {
        /* 1. After `type ` -> All 45 Rule-46 + Graphics + Frontier archetypes */
        if (/^\s*type\s+$/.test(lead)) {
          ARCHETYPES.forEach(function (a) {
            items.push({
              label: a.id,
              insertText: a.id,
              kind: 'archetype',
              tone: a.tone,
              icon: a.icon,
              detail: a.group + ' archetype',
              doc: a.doc + ' Fields: ' + a.keys.slice(0, 6).join(', ') + '.'
            });
          });
          return {
            prefix: prefix,
            startCol0: pStart,
            endCol0: col0,
            items: rankAndTrimItems(prefix, items, 45)
          };
        }

        /* 2. After `= ` -> booleans & engine enums */
        if (/=\s*$/.test(lead)) {
          ['true', 'false'].forEach(function (b) {
            items.push({ label: b, insertText: b, kind: 'bool', tone: 'gold', icon: 'check', detail: 'bool', doc: 'Boolean literal.' });
          });
          COMMON_ENUMS.forEach(function (en) {
            items.push({ label: en, insertText: '"' + en + '"', kind: 'enum', tone: 'rust', icon: 'list', detail: 'Engine enum', doc: 'Validated DOOM (2016) enum constant.' });
          });
          return {
            prefix: prefix,
            startCol0: pStart,
            endCol0: col0,
            items: rankAndTrimItems(prefix, items, 40)
          };
        }

        /* 3. Active renderParms list / item scope, archetype & decl folder fields */
        if (rpScope && rpScope.inContainer) {
          items.push({
            label: 'num',
            insertText: 'num = 1;',
            kind: 'field',
            tone: 'gold',
            icon: 'sliders',
            detail: 'int (idList count)',
            badge: 'LIST',
            doc: 'Total `item[0..num-1]` slots in `renderParms` (including inherited base slots).'
          });
          items.push({
            label: 'item[0]',
            insertText: 'item[0] = {\n    parm = "";\n    value = "{ 0, 0, 0, 0 }";\n}',
            kind: 'block',
            tone: 'gold',
            icon: 'braces',
            detail: 'idRenderParm (slot 0)',
            badge: 'LIST',
            doc: 'Indexed `idRenderParm` (`parm` + `value`) entry inside `renderParms`.'
          });
          return {
            prefix: prefix,
            startCol0: pStart,
            endCol0: col0,
            items: rankAndTrimItems(prefix, items, 40)
          };
        }
        if (rpScope && rpScope.inItem) {
          items.push({
            label: 'parm',
            insertText: 'parm = "";',
            kind: 'field',
            tone: 'teal',
            icon: 'sliders',
            detail: 'idDeclRenderParm*',
            badge: 'idRenderParm',
            doc: 'Shipped or mod `idDeclRenderParm` name (must be non-empty to avoid Play NULL dereference).'
          });
          items.push({
            label: 'value',
            insertText: 'value = "{ 0, 0, 0, 0 }";',
            kind: 'field',
            tone: 'blue',
            icon: 'sliders',
            detail: 'idStr (Vec4 / Tex)',
            badge: 'idRenderParm',
            doc: 'Shader parameter literal (`{ x, y, z, w }` tuple, scalar, or texture path).'
          });
          return {
            prefix: prefix,
            startCol0: pStart,
            endCol0: col0,
            items: rankAndTrimItems(prefix, items, 40)
          };
        }

        var fieldSet = inferActiveDeclFieldSet();
        Object.keys(fieldSet).forEach(function (fk) {
          var isArchKw = !!DECL_KEYWORDS[fk];
          items.push({
            label: fk,
            insertText: fk,
            kind: isArchKw ? 'keyword' : 'field',
            tone: isArchKw ? 'violet' : 'blue',
            icon: isArchKw ? 'braces' : 'sliders',
            detail: isArchKw ? 'Decl block/keyword' : 'Decl property',
            doc: 'Valid declaration field or sub-block `' + fk + '` for `' + (S.relPath || 'decl') + '`.'
          });
        });
        return {
          prefix: prefix,
          startCol0: pStart,
          endCol0: col0,
          items: rankAndTrimItems(prefix, items, 40)
        };
      }

      /* --- C. JSON & .map Completions --- */
      if (S.lang === 'json') {
        var base = S.relPath.slice(S.relPath.lastIndexOf('/') + 1).toLowerCase();
        var jlist = JSON_SCHEMAS[base] || JSON_SCHEMAS['default'];
        jlist.forEach(function (jf) {
          items.push({
            label: jf.key, insertText: '"' + jf.key + '": ', kind: 'property',
            tone: 'gold', icon: 'key', detail: jf.detail, doc: jf.doc
          });
        });
      } else if (S.lang === 'map') {
        MAP_CLASSNAMES.forEach(function (mc) {
          items.push({
            label: mc.id, insertText: mc.id, kind: 'entity',
            tone: 'module', icon: 'layers', detail: 'Valve 220 entity', doc: mc.doc
          });
        });
      }

      return {
        prefix: prefix,
        startCol0: pStart,
        endCol0: col0,
        items: rankAndTrimItems(prefix, items, 40)
      };
    }

    function rankAndTrimItems(prefix, list, limit) {
      var scored = [];
      var seen = Object.create(null);
      for (var i = 0; i < list.length; i++) {
        var it = list[i];
        if (!it || !it.label || seen[it.label]) continue;
        var sc = fuzzyScore(prefix, it.label);
        if (sc < 0) continue;
        seen[it.label] = true;
        scored.push({ item: it, score: sc + (it.fromBackend ? 25 : 0) });
      }
      scored.sort(function (a, b) {
        if (b.score !== a.score) return b.score - a.score;
        return a.item.label < b.item.label ? -1 : 1;
      });
      var out = [];
      var cap = Math.min(limit || 40, scored.length);
      for (var k = 0; k < cap; k++) out.push(scored[k].item);
      return out;
    }

    function caretScreenCoords(line0, col0) {
      if (!ta) return { x: 400, y: 200 };
      measureCharWidth();
      var rect = ta.getBoundingClientRect();
      var visCol = visualColFromChar(S.lines[line0] || '', col0);
      var x = rect.left + PAD_LEFT + visCol * S.charWidth - (ta.scrollLeft || 0);
      var y = rect.top + PAD_TOP + (line0 + 1) * LINE_H - (ta.scrollTop || 0);
      x = Math.max(rect.left + 8, Math.min(window.innerWidth - 360, x));
      y = Math.max(rect.top + LINE_H, Math.min(window.innerHeight - 60, y));
      return { x: Math.round(x), y: Math.round(y) };
    }

    function realmPillHtml(item) {
      if (item.hostWarn) return '<span class="ci-pill ci-pill-hostwarn">[Host-Only]</span>';
      var r = String(item.realm || '').toUpperCase();
      if (r === 'SERVER') return '<span class="ci-pill ci-pill-server">SERVER</span>';
      if (r === 'CLIENT') return '<span class="ci-pill ci-pill-client">CLIENT</span>';
      if (r === 'SHARED') return '<span class="ci-pill ci-pill-shared">SHARED</span>';
      if (r === 'CHEATKEEP') return '<span class="ci-pill ci-pill-cheatkeep">CHEATKEEP</span>';
      var b = String(item.badge || '').toUpperCase();
      if (b === 'MOD') return '<span class="ci-pill ci-pill-mod">MOD</span>';
      if (b === 'STOCK') return '<span class="ci-pill ci-pill-stock">STOCK</span>';
      if (b) return '<span class="ci-pill">' + esc(b) + '</span>';
      return '';
    }

    function renderAutocompletePopup() {
      if (!S.acOpen || !S.acItems.length) {
        popupShell.hidden = true;
        S.acOpen = false;
        return;
      }
      if (S.acIndex >= S.acItems.length) S.acIndex = 0;
      if (S.acIndex < 0) S.acIndex = S.acItems.length - 1;

      var html = '';
      for (var i = 0; i < S.acItems.length; i++) {
        var it = S.acItems[i];
        html += '<button type="button" role="option" class="ci-ac-row' + (i === S.acIndex ? ' active' : '') +
          '" aria-selected="' + (i === S.acIndex ? 'true' : 'false') + '" data-ac-idx="' + i + '">' +
          toneIcon(it.icon || 'braces', it.tone || 'blue') +
          '<span class="ci-ac-label">' + esc(it.label) + '</span>' +
          (it.detail ? '<span class="ci-ac-detail">' + esc(it.detail) + '</span>' : '') +
          realmPillHtml(it) +
          '</button>';
      }
      elPopup.innerHTML = html;

      var sel = S.acItems[S.acIndex];
      if (sel) {
        var docParts = String(sel.doc || '').split('\n');
        var mainDoc = docParts[0] || 'Doomforge schema symbol.';
        var warnDoc = docParts.length > 1 ? docParts.slice(1).join(' ') : '';
        elPopupDetail.innerHTML =
          '<div class="ci-doc-head">' +
            '<span class="ci-doc-title">' + esc(sel.label) + '</span>' +
            realmPillHtml(sel) +
          '</div>' +
          (sel.detail ? '<div class="ci-doc-type">' + esc(sel.detail) + '</div>' : '') +
          '<div class="ci-doc-body">' + esc(mainDoc) + '</div>' +
          (warnDoc ? '<div class="ci-doc-warn">' + esc(warnDoc) + '</div>' : '');
        elPopupDetail.hidden = false;
      } else {
        elPopupDetail.hidden = true;
      }

      var pt = caretScreenCoords(S.acReplaceLine, S.acReplaceStartCol);
      var popupW = 340, detailW = 284;
      var shellW = popupW + detailW;
      var rightSpace = window.innerWidth - pt.x - popupW;
      var flipLeft = rightSpace < detailW;
      popupShell.classList.toggle('flip-left', flipLeft);
      var left = pt.x;
      if (flipLeft) {
        left = Math.max(12, Math.min(window.innerWidth - popupW - 12, pt.x - detailW));
      } else if (left + shellW > window.innerWidth - 12) {
        left = Math.max(12, window.innerWidth - shellW - 12);
      }
      var top = pt.y + 2;
      if (top + 244 > window.innerHeight - 12) {
        top = Math.max(12, pt.y - LINE_H - 242);
      }
      popupShell.style.left = left + 'px';
      popupShell.style.top = top + 'px';
      popupShell.hidden = false;

      var activeBtn = elPopup.querySelector('.ci-ac-row.active');
      if (activeBtn && activeBtn.scrollIntoView) {
        activeBtn.scrollIntoView({ block: 'nearest' });
      }
    }

    function commitAutocomplete(idx) {
      if (!S.acOpen || idx < 0 || idx >= S.acItems.length || !ta || !S.editable) {
        closeAutocomplete();
        return false;
      }
      pushUndoSnapshot(true);
      var item = S.acItems[idx];
      var ins = item.insertText != null ? String(item.insertText) : String(item.label);
      var caretDelta = ins.length;
      var m0 = ins.indexOf('$0');
      if (m0 >= 0) {
        ins = ins.replace('$0', '');
        caretDelta = m0;
      }
      var lineStart = S.lineOffsets[S.acReplaceLine] || 0;
      var repStart = lineStart + S.acReplaceStartCol;
      var repEnd = lineStart + S.acReplaceEndCol;
      var cur = ta.value;
      var next = cur.slice(0, repStart) + ins + cur.slice(repEnd);
      var nextCaret = repStart + caretDelta;

      closeAutocomplete();
      ta.value = next;
      ta.focus();
      ta.setSelectionRange(nextCaret, nextCaret);
      applyIncrementalEdit(next);
      if (host.onDirtyChange) host.onDirtyChange(true);
      scheduleFastLint();
      return true;
    }

    function closeAutocomplete() {
      S.acOpen = false;
      popupShell.hidden = true;
    }

    function triggerAutocomplete(explicit) {
      if (!ta) return;
      elHoverCard.hidden = true;
      S.hoverOpen = false;
      updateCaretAndMatcher();
      var built = buildClientCompletions(S.caretLine, S.caretCol);
      S.clientAcItems = built.items;
      S.acReplaceLine = S.caretLine;
      S.acReplaceStartCol = built.startCol0;
      S.acReplaceEndCol = built.endCol0;

      if (built.items.length > 0 || explicit) {
        S.acItems = built.items;
        S.acIndex = 0;
        S.acOpen = S.acItems.length > 0;
        renderAutocompletePopup();
      } else {
        closeAutocomplete();
      }

      var reqId = ++S.reqSeq;
      S.activeCompleteReqId = reqId;
      var physLn1 = projToPhysLine0(S.caretLine) + 1;
      post({
        cmd: 'codeIntelComplete',
        reqId: reqId,
        relPath: S.relPath,
        text: getCanonicalText(),
        line: physLn1,
        col: S.caretCol + 1,
        maxItems: 40
      });
    }

    /* ---------------------------------------------------------------------
     * Parameter Signature Help (#ciSigHelp on `(` and `,`)
     * --------------------------------------------------------------------- */
    function resolveClientSignature(line0, col0) {
      if (S.lang !== 'lua') return null;
      var ln = S.lines[line0] || '';
      var before = ln.slice(0, col0);

      /* Walk backward to find enclosing unclosed `(` and count commas at depth 0 */
      var depth = 0, commas = 0, openParen = -1;
      for (var i = before.length - 1; i >= 0; i--) {
        var ch = before.charCodeAt(i);
        if (ch === 41) depth++;
        else if (ch === 40) {
          if (depth === 0) { openParen = i; break; }
          depth--;
        } else if (ch === 44 && depth === 0) {
          commas++;
        }
      }
      if (openParen < 0) return null;

      var head = before.slice(0, openParen).trim();
      var m = head.match(/([a-zA-Z_][a-zA-Z0-9_]*)([.:])([a-zA-Z_][a-zA-Z0-9_]*)$/);
      if (!m) return null;

      var recv = inferLuaReceiverType(m[1], line0);
      var method = null;
      if (m[2] === '.' && recv && recv.kind === 'namespace' && LUA_API_TABLES[recv.id]) {
        var list = LUA_API_TABLES[recv.id].members;
        for (var k = 0; k < list.length; k++) {
          if (list[k].name === m[3]) { method = list[k]; break; }
        }
      } else if (m[2] === ':') {
        var chain = (recv && recv.kind === 'handle' && HANDLE_PARENTS[recv.id])
          ? HANDLE_PARENTS[recv.id] : ['Player', 'AI', 'Actor', 'Entity', 'Sound', 'DamageView'];
        for (var ci = 0; ci < chain.length && !method; ci++) {
          var hl = HANDLE_METHODS[chain[ci]] || [];
          for (var hi = 0; hi < hl.length; hi++) {
            if (hl[hi].name === m[3]) { method = hl[hi]; break; }
          }
        }
      }
      if (!method) return null;

      return {
        activeSig: 0,
        activeParam: commas,
        signatures: [{
          label: method.sig,
          realm: method.realm,
          doc: method.doc,
          params: method.params || []
        }]
      };
    }

    function renderSignatureHelp(sigData) {
      if (!sigData || !Array.isArray(sigData.signatures) || !sigData.signatures.length) {
        elSigHelp.hidden = true;
        S.sigOpen = false;
        return;
      }
      var sig = sigData.signatures[sigData.activeSig || 0] || sigData.signatures[0];
      var pIdx = sigData.activeParam || 0;
      var params = sig.params || [];

      var paramHtml = params.map(function (p, i) {
        var lbl = esc(p.label || p.name || ('arg' + (i + 1)));
        return i === pIdx ? '<span class="ci-sig-active-param">' + lbl + '</span>' : '<span>' + lbl + '</span>';
      }).join(', ');

      var fnHead = sig.label ? sig.label.split('(')[0] : 'fn';
      var activeParamDoc = (params[pIdx] && params[pIdx].doc) ? params[pIdx].doc : (sig.doc || '');

      elSigHelp.innerHTML =
        '<div class="ci-sig-line">' +
          '<span>' + esc(fnHead) + '(' + paramHtml + ')</span>' +
          realmPillHtml({ realm: sig.realm }) +
        '</div>' +
        (activeParamDoc ? '<div class="ci-sig-doc">' + esc(activeParamDoc) + '</div>' : '');

      var pt = caretScreenCoords(S.caretLine, S.caretCol);
      elSigHelp.style.left = Math.max(12, Math.min(window.innerWidth - 460, pt.x)) + 'px';
      elSigHelp.style.top = Math.max(12, pt.y - LINE_H - 58) + 'px';
      elSigHelp.hidden = false;
      S.sigOpen = true;
    }

    function triggerSignatureHelp() {
      if (!ta) return;
      updateCaretAndMatcher();
      var localSig = resolveClientSignature(S.caretLine, S.caretCol);
      if (localSig) renderSignatureHelp(localSig);
      else { elSigHelp.hidden = true; S.sigOpen = false; }

      var reqId = ++S.reqSeq;
      S.activeSigReqId = reqId;
      post({
        cmd: 'codeIntelSigHelp',
        reqId: reqId,
        relPath: S.relPath,
        text: getCanonicalText(),
        line: projToPhysLine0(S.caretLine) + 1,
        col: S.caretCol + 1
      });
    }

    /* ---------------------------------------------------------------------
     * Pointer Dwell Hover Cards (#ciHoverCard)
     * --------------------------------------------------------------------- */
    function buildClientHover(viewLine, col0) {
      if (viewLine < 0 || viewLine >= S.lines.length) return null;
      var ln = S.lines[viewLine];
      var lineDiags = diagMapForProjectedLine(viewLine);

      /* Extract quoted string or word at col0 */
      var quoted = '';
      for (var i = 0; i < ln.length; i++) {
        var q = ln.charCodeAt(i);
        if (q !== 34 && q !== 39) continue;
        var j = i + 1;
        while (j < ln.length && ln.charCodeAt(j) !== q) { if (ln.charCodeAt(j) === 92) j++; j++; }
        if (col0 >= i && col0 <= j) {
          quoted = ln.slice(i + 1, j);
          break;
        }
        i = j;
      }

      var word = '';
      var a = Math.max(0, Math.min(ln.length - 1, col0));
      if (ln.length > 0 && isIdentChar(ln.charCodeAt(a))) {
        var ws = a, we = a + 1;
        while (ws > 0 && isIdentChar(ln.charCodeAt(ws - 1))) ws--;
        while (we < ln.length && isIdentChar(ln.charCodeAt(we))) we++;
        word = ln.slice(ws, we);
      }

      var card = null;
      var nodeM = ln.match(/@df:(node|state|section|brush)\s+([A-Za-z0-9_.\-]+)/);
      if (nodeM) {
        card = {
          title: '@df:' + nodeM[1] + ' ' + nodeM[2],
          subtitle: 'Bidirectional Visual-Node Anchor',
          realm: 'SHARED',
          body: 'Linked visual graph / studio node `' + nodeM[2] + '`. Click the gutter workflow badge or press F12 to jump to Visual / Logic.',
          defLink: { targetKind: 'visual_node', nodeId: nodeM[2], vscriptKind: nodeM[1] }
        };
      } else if (quoted && looksLikeAssetString(quoted, '')) {
        var st = host.getState ? host.getState() : {};
        var isMod = (st.files || []).some(function (f) {
          return f.path.toLowerCase() === quoted.toLowerCase() || f.path.toLowerCase() === (quoted + '.decl').toLowerCase();
        });
        card = {
          title: quoted,
          subtitle: isMod ? 'Mod override' : 'Stock / Mod Resource Path',
          realm: '',
          body: (isMod ? 'Resolved in active mod workspace.' : 'Resolves against active mod overrides or DOOM (2016) stock archives.') + ' Ctrl+Click or press F12 to inspect.',
          defLink: { line: projToPhysLine0(viewLine) + 1, col: col0 + 1 }
        };
      } else if (S.lang === 'lua' && word) {
        /* Check namespace.member or namespace */
        var dotM = ln.match(new RegExp('([a-zA-Z_][a-zA-Z0-9_]*)([.:])' + word + '\\b'));
        if (dotM && LUA_API_TABLES[dotM[1]]) {
          var mems = LUA_API_TABLES[dotM[1]].members;
          for (var mi = 0; mi < mems.length; mi++) {
            if (mems[mi].name === word) {
              card = {
                title: mems[mi].sig,
                subtitle: 'Return: ' + mems[mi].ret + ' | Auto-freed on round teardown',
                realm: mems[mi].realm,
                body: mems[mi].doc
              };
              break;
            }
          }
        } else if (LUA_API_TABLES[word]) {
          card = {
            title: word + '.*',
            subtitle: 'Snapmap+ / Doomforge Lua Module',
            realm: 'SHARED',
            body: LUA_API_TABLES[word].doc
          };
        }
      } else if (S.lang === 'decl' && word) {
        if (ARCHETYPE_MAP[word]) {
          card = {
            title: 'type ' + word,
            subtitle: ARCHETYPE_MAP[word].group + ' Archetype (Rule-46 / Phase 8)',
            realm: '',
            body: ARCHETYPE_MAP[word].doc + ' Allowed keys: ' + ARCHETYPE_MAP[word].keys.join(', ') + '.'
          };
        } else if (DECL_KEYWORDS[word]) {
          card = {
            title: word,
            subtitle: 'idTech 6 / Rule-46 Declaration Keyword',
            realm: '',
            body: 'Structural declaration block or inheritance directive.'
          };
        }
      }

      if (!card && lineDiags.length > 0) {
        card = {
          title: lineDiags[0].code || 'Diagnostic',
          subtitle: 'Line ' + (projToPhysLine0(viewLine) + 1),
          realm: '',
          body: ''
        };
      }
      if (card) card.diags = lineDiags;
      return card;
    }

    function renderHoverCard(card, clientX, clientY, viewLine, col0, skipBackendFetch) {
      if (!card) {
        elHoverCard.hidden = true;
        S.hoverOpen = false;
        return;
      }
      var diags = card.diags || diagMapForProjectedLine(viewLine);
      var hasFix = diags.some(function (d) { return d.hasFix; });
      S.hoverDefLink = card.defLink || null;
      S.hoverDiagLine = viewLine;

      var diagHtml = '';
      for (var i = 0; i < diags.length; i++) {
        var crash = isPlayCrashDiag(diags[i]);
        var dCls = 'ci-hover-diag' + (diags[i].severity === 'error' ? ' err' : '') + (crash ? ' play-crash' : '');
        var msgTxt = crash ? stripPlayCrashPrefix(diags[i].message) : diags[i].message;
        diagHtml += '<div class="' + dCls + '">' +
          (crash ? '<span class="ci-crash-tag">Play crash</span>' : '') +
          esc(msgTxt) + '</div>';
      }

      var actionsHtml = '';
      if (S.hoverDefLink || hasFix) {
        actionsHtml = '<div class="ci-hover-actions">' +
          (hasFix ? '<button type="button" class="btn st-btn small" data-hover-act="fix">Quick Fix (Ctrl+.)</button>' : '') +
          (S.hoverDefLink ? '<button type="button" class="btn st-btn small" data-hover-act="def">Go to Definition (F12)</button>' : '') +
          '</div>';
      }

      elHoverCard.innerHTML =
        '<div class="ci-hover-head">' +
          '<span class="ci-hover-title">' + esc(card.title || '') + '</span>' +
          realmPillHtml({ realm: card.realm }) +
        '</div>' +
        (card.subtitle ? '<div class="ci-hover-sub">' + esc(card.subtitle) + '</div>' : '') +
        (card.body ? '<div class="ci-hover-body">' + esc(card.body) + '</div>' : '') +
        diagHtml +
        actionsHtml;

      var left = Math.max(12, Math.min(window.innerWidth - 396, clientX + 8));
      var top = Math.max(12, Math.min(window.innerHeight - 180, clientY + 14));
      elHoverCard.style.left = left + 'px';
      elHoverCard.style.top = top + 'px';
      elHoverCard.hidden = false;
      S.hoverOpen = true;

      if (!skipBackendFetch) {
        /* Also query C++ backend hover for live byte size / stock container metadata */
        var reqId = ++S.reqSeq;
        S.activeHoverReqId = reqId;
        S.lastHoverCoords = { x: clientX, y: clientY, vline: viewLine };
        post({
          cmd: 'codeIntelHover',
          reqId: reqId,
          relPath: S.relPath,
          text: getCanonicalText(),
          line: projToPhysLine0(viewLine) + 1,
          col: col0 + 1
        });
      }
    }

    function showHoverAtLineCol(line1Based, col1Based) {
      var vline = physToProjLine0(Math.max(0, (line1Based || 1) - 1));
      var col0 = Math.max(0, (col1Based || 1) - 1);
      var card = buildClientHover(vline, col0);
      var pt = caretScreenCoords(vline, col0);
      if (card) {
        renderHoverCard(card, pt.x, pt.y, vline, col0);
      } else {
        renderHoverCard(null, pt.x, pt.y, vline, col0);
        var reqId = ++S.reqSeq;
        S.activeHoverReqId = reqId;
        S.lastHoverCoords = { x: pt.x, y: pt.y, vline: vline };
        post({
          cmd: 'codeIntelHover',
          reqId: reqId,
          relPath: S.relPath,
          text: getCanonicalText(),
          line: projToPhysLine0(vline) + 1,
          col: col0 + 1
        });
      }
      return S.hoverOpen;
    }

    /* ---------------------------------------------------------------------
     * Ctrl+. / Gutter Quick-Fix Menu (#ciQuickFixMenu)
     * --------------------------------------------------------------------- */
    function triggerQuickFix(viewLineOpt, anchorX, anchorY) {
      var vline = (typeof viewLineOpt === 'number') ? viewLineOpt : S.caretLine;
      var diags = diagMapForProjectedLine(vline);
      var fixes = [];
      for (var i = 0; i < diags.length; i++) {
        if (diags[i].hasFix) {
          fixes.push({
            label: (diags[i].fix && diags[i].fix.summary) || ('Fix: ' + diags[i].message),
            diag: diags[i]
          });
        }
      }
      if (!fixes.length) {
        toast('No automatic quick-fixes on line ' + (projToPhysLine0(vline) + 1) + '.', 'info');
        return false;
      }

      S.qfFixes = fixes;
      S.qfIndex = 0;
      S.qfOpen = true;

      var html = '<div class="ci-qf-head">Quick Fixes (Line ' + (projToPhysLine0(vline) + 1) + ')</div>';
      for (var k = 0; k < fixes.length; k++) {
        html += '<button type="button" class="ci-qf-btn' + (k === 0 ? ' active' : '') + '" data-qf-idx="' + k + '">' +
          iconSvg('sparkles') + '<span>' + esc(fixes[k].label) + '</span></button>';
      }
      elQuickFix.innerHTML = html;

      var pt = (typeof anchorX === 'number') ? { x: anchorX, y: anchorY } : caretScreenCoords(vline, 0);
      elQuickFix.style.left = Math.max(12, Math.min(window.innerWidth - 360, pt.x)) + 'px';
      elQuickFix.style.top = Math.max(12, Math.min(window.innerHeight - 140, pt.y + 4)) + 'px';
      elQuickFix.hidden = false;
      return true;
    }

    function executeQuickFix(idx) {
      if (!S.qfOpen || idx < 0 || idx >= S.qfFixes.length) return;
      var entry = S.qfFixes[idx];
      elQuickFix.hidden = true;
      S.qfOpen = false;

      if (entry.diag.verifyDiagIndex >= 0 && host.onApplyVerifyQuickFix) {
        unfoldAll();
        host.onApplyVerifyQuickFix(entry.diag.verifyDiagIndex);
        return;
      }

      if (entry.diag.fix) {
        unfoldAll();
        post({
          cmd: 'codeIntelApplyFix',
          relPath: S.relPath,
          text: getCanonicalText(),
          fixJson: JSON.stringify(entry.diag.fix)
        });
      }
    }

    /* ---------------------------------------------------------------------
     * Ctrl+Click / F12 Go-to-Definition, Alt+Left/Right & Stock Inspector
     * --------------------------------------------------------------------- */
    function currentNavEntry() {
      return {
        relPath: S.relPath,
        isStock: !!S.stockMeta,
        stockPath: S.stockMeta ? S.stockMeta.stockPath : '',
        line: projToPhysLine0(S.caretLine) + 1,
        col: S.caretCol + 1
      };
    }

    function pushNavHistory() {
      if (!S.relPath) return;
      S.navBack.push(currentNavEntry());
      if (S.navBack.length > 64) S.navBack.shift();
      S.navFwd.length = 0;
      syncStockBanner();
    }

    function navigateToEntry(entry) {
      if (!entry) return;
      if (entry.isStock && entry.stockPath) {
        S.pendingReveal = { line: entry.line || 1, col: entry.col || 1 };
        post({ cmd: 'codeIntelInspectStock', stockPath: entry.stockPath });
      } else if (entry.relPath && host.onOpenModFile) {
        host.onOpenModFile(entry.relPath, entry.line || 1, entry.col || 1);
      }
    }

    function navigateBack() {
      if (!S.navBack.length) return false;
      var target = S.navBack.pop();
      S.navFwd.push(currentNavEntry());
      navigateToEntry(target);
      return true;
    }

    function navigateForward() {
      if (!S.navFwd.length) return false;
      var target = S.navFwd.pop();
      S.navBack.push(currentNavEntry());
      navigateToEntry(target);
      return true;
    }

    function handleResolvedDefinition(res) {
      if (!res || !res.ok) {
        toast('No definition target found under cursor.', 'info');
        return false;
      }
      if (res.targetKind === 'visual_node' && res.nodeId) {
        if (host.onJumpToVisualNode) host.onJumpToVisualNode(res.nodeId, res.vscriptKind || 'logic');
        return true;
      }
      if ((res.targetKind === 'mod_file' || res.targetKind === 'lua_symbol') && res.relPath) {
        pushNavHistory();
        if (res.relPath === S.relPath && !S.stockMeta) {
          revealRange(res.line || 1, res.line || 1, { unfold: true, flash: true, col1Based: res.col || 1 });
        } else if (host.onOpenModFile) {
          host.onOpenModFile(res.relPath, res.line || 1, res.col || 1);
        }
        return true;
      }
      if (res.targetKind === 'stock_asset' && res.stockPath) {
        pushNavHistory();
        if (res.preview && host.onOpenStockInspect) {
          host.onOpenStockInspect(res);
        } else {
          post({ cmd: 'codeIntelInspectStock', stockPath: res.stockPath });
        }
        return true;
      }
      return false;
    }

    function triggerGoToDefinition(physLine1Opt, col1Opt) {
      var ln1 = physLine1Opt || (projToPhysLine0(S.caretLine) + 1);
      var col1 = col1Opt || (S.caretCol + 1);
      dismissOverlays();
      post({
        cmd: 'codeIntelResolveDef',
        relPath: S.relPath,
        text: getCanonicalText(),
        line: ln1,
        col: col1
      });
    }

    function formatBytesHuman(bytes) {
      var n = Number(bytes || 0);
      if (!isFinite(n) || n <= 0) return '0 B';
      if (n < 1024) return Math.round(n) + ' B';
      if (n < 1048576) return (n / 1024).toFixed(1) + ' KB';
      return (n / 1048576).toFixed(2) + ' MB';
    }

    function synthesizeHexDumpFallback(txt) {
      var src = String(txt || '');
      var lim = Math.min(src.length, 4096);
      var rows = [];
      for (var off = 0; off < lim; off += 16) {
        var addr = ('00000000' + off.toString(16).toUpperCase()).slice(-8);
        var hexCols = [];
        var asc = '';
        for (var j = 0; j < 16; j++) {
          if (off + j < lim) {
            var b = src.charCodeAt(off + j) & 0xFF;
            hexCols.push(('0' + b.toString(16).toUpperCase()).slice(-2));
            asc += (b >= 32 && b <= 126) ? String.fromCharCode(b) : '.';
          } else {
            hexCols.push('  ');
          }
        }
        rows.push(addr + '  ' + hexCols.slice(0, 8).join(' ') + '  ' + hexCols.slice(8).join(' ') + '  |' + asc + '|');
      }
      return rows.join('\n');
    }

    function setBinaryViewMode(mode) {
      if (!S.binaryMeta || S.editable || !ta) return;
      var nextMode = (mode === 'hex') ? 'hex' : 'decompiled';
      if (S.binaryViewMode === nextMode) return;
      S.binaryViewMode = nextMode;
      var body = (nextMode === 'hex')
        ? (S.hexText || (S.hexText = synthesizeHexDumpFallback(S.decompiledText)))
        : S.decompiledText;
      S.lang = (nextMode === 'hex') ? 'text' : detectLang(S.relPath, S.category, S.binaryMeta.binaryFormat);
      S.multiCursors = [];
      S.foldedSpans.length = 0;
      ta.value = body;
      ta.scrollTop = 0;
      ta.scrollLeft = 0;
      syncStockBanner();
      rebuildFullModel(body);
      S.caretLine = 0;
      S.caretCol = 0;
      S.matchPair = null;
      renderVirtualViewport(true);
    }

    function syncStockBanner() {
      if (!wrap || !stockBanner) return;
      if (S.stockMeta) {
        var sm = S.stockMeta;
        var backBtn = S.navBack.length > 0
          ? '<button type="button" class="btn st-btn small" id="ciBtnStockBack" title="Navigate back (Alt+Left)">Back</button>'
          : '';
        var overrideBtn = sm.canOverride
          ? '<button type="button" class="btn st-btn small primary" id="ciBtnCopyOverride" title="Copy editable declaration override into active mod">Copy Override to Mod</button>'
          : '<span class="ci-pill">Read-Only Engine Policy</span>';

        stockBanner.innerHTML =
          backBtn +
          toneIcon('lock', 'gold') +
          '<span class="ci-stock-meta">Stock Archive (<strong>' + esc(sm.container || 'gameresources') + '</strong>) &middot; <strong>' +
            esc(sm.stockPath || S.relPath) + '</strong>' +
            (sm.size ? ' (' + esc(formatBytesHuman(sm.size)) + ')' : '') + '</span>' +
          overrideBtn;
        stockBanner.hidden = false;
        wrap.classList.add('ci-has-banner');
        return;
      }
      if (!S.editable && S.binaryMeta && S.binaryMeta.binaryFormat) {
        var bm = S.binaryMeta;
        var fmtUpper = String(bm.binaryFormat).toUpperCase();
        var szTxt = formatBytesHuman(bm.size || S.decompiledText.length);
        stockBanner.innerHTML =
          toneIcon('file-code', 'teal') +
          '<span class="ci-stock-meta">Decompiled DOOM 2016 <strong>' + esc(fmtUpper) + '</strong> (' + esc(szTxt) + ')</span>' +
          '<div class="ti-segmented ci-banner-seg" role="group" aria-label="Binary resource view">' +
            '<button type="button" class="ti-seg-btn' + (S.binaryViewMode === 'decompiled' ? ' active' : '') + '" data-bin-view="decompiled">Decompiled</button>' +
            '<button type="button" class="ti-seg-btn' + (S.binaryViewMode === 'hex' ? ' active' : '') + '" data-bin-view="hex">Hex</button>' +
          '</div>';
        stockBanner.hidden = false;
        wrap.classList.add('ci-has-banner');
        return;
      }
      stockBanner.hidden = true;
      wrap.classList.remove('ci-has-banner');
    }

    /* ---------------------------------------------------------------------
     * Bidirectional Code Reveal & Pulse (.ci-flash-line)
     * --------------------------------------------------------------------- */
    function revealRange(startLine1Based, endLine1Based, opts) {
      if (!ta) return;
      var o = opts || {};
      if (o.unfold !== false && S.foldedSpans.length > 0) {
        unfoldAll();
      }
      var s0 = Math.max(0, Math.min(S.lines.length - 1, (parseInt(startLine1Based, 10) || 1) - 1));
      var e0 = Math.max(s0, Math.min(S.lines.length - 1, (parseInt(endLine1Based, 10) || (s0 + 1)) - 1));
      var col0 = o.col1Based ? Math.max(0, o.col1Based - 1) : 0;

      var offStart = S.lineOffsets[s0] + Math.min(col0, S.lines[s0].length);
      var offEnd = o.col1Based ? offStart : (S.lineOffsets[e0] + S.lines[e0].length);

      ta.focus();
      ta.setSelectionRange(offStart, offEnd);
      var vpH = ta.clientHeight || 420;
      ta.scrollTop = Math.max(0, PAD_TOP + s0 * LINE_H - Math.round(vpH * 0.35));

      if (o.flash !== false) {
        S.flashLine = s0;
        if (S.flashTimer) clearTimeout(S.flashTimer);
        S.flashTimer = setTimeout(function () {
          S.flashLine = -1;
          renderVirtualViewport(true);
        }, 720);
      }
      updateCaretAndMatcher();
      renderVirtualViewport(true);
    }

    function closeRenamePopover(focusEditor) {
      if (S.renameTimer) { clearTimeout(S.renameTimer); S.renameTimer = null; }
      S.renameOpen = false;
      elRenameBox.hidden = true;
      if (focusEditor && ta) ta.focus();
    }

    function dismissOverlays() {
      closeAutocomplete();
      elSigHelp.hidden = true;
      S.sigOpen = false;
      elHoverCard.hidden = true;
      S.hoverOpen = false;
      elQuickFix.hidden = true;
      S.qfOpen = false;
      closeRenamePopover(false);
    }

    /* ---------------------------------------------------------------------
     * VS Code Editing Commands & F2 Inline Rename Popover (#ciRenameBox)
     * --------------------------------------------------------------------- */
    function toggleLineComment() {
      if (!ta || !S.editable) return false;
      autoUnfoldSelectionIfNeeded();
      var cPfx = S.lang === 'lua' ? '-- ' : '// ';
      var cBare = S.lang === 'lua' ? '--' : '//';
      var lineSet = Object.create(null);
      if (S.multiCursors.length > 1) {
        for (var mi = 0; mi < S.multiCursors.length; mi++) {
          var mc = S.multiCursors[mi];
          var ml0 = offsetToLineCol(Math.min(mc.anchor, mc.head)).line;
          var ml1 = offsetToLineCol(Math.max(mc.anchor, mc.head)).line;
          for (var ml = ml0; ml <= ml1; ml++) lineSet[ml] = true;
        }
      } else {
        var s0 = ta.selectionStart || 0;
        var e0 = ta.selectionEnd || s0;
        var l0 = offsetToLineCol(s0).line;
        var l1 = offsetToLineCol(e0).line;
        if (e0 > s0 && offsetToLineCol(e0).col === 0 && l1 > l0) l1--;
        for (var ln = l0; ln <= l1; ln++) lineSet[ln] = true;
      }
      var targetLines = Object.keys(lineSet).map(function (x) { return parseInt(x, 10); }).sort(function (a, b) { return a - b; });
      if (!targetLines.length) return false;

      var allCmt = true;
      var hasNonEmpty = false;
      for (var ti = 0; ti < targetLines.length; ti++) {
        var tr = (S.lines[targetLines[ti]] || '').trim();
        if (!tr) continue;
        hasNonEmpty = true;
        if (tr.indexOf(cBare) !== 0) { allCmt = false; break; }
      }
      if (!hasNonEmpty) allCmt = false;

      pushUndoSnapshot(true);
      var arr = S.lines.slice();
      var uncmtRe = new RegExp('^(\\s*)' + cBare.replace('/', '\\/') + ' ?');
      for (var k = 0; k < targetLines.length; k++) {
        var idx = targetLines[k];
        var orig = arr[idx] || '';
        if (!orig.trim()) continue;
        if (allCmt) arr[idx] = orig.replace(uncmtRe, '$1');
        else arr[idx] = orig.replace(/^(\s*)/, '$1' + cPfx);
      }
      var nextTxt = arr.join('\n');
      ta.value = nextTxt;
      S.multiCursors = [];
      rebuildFullModel(nextTxt);
      S.canonicalBackup = nextTxt;
      var firstOff = S.lineOffsets[targetLines[0]];
      var lastLine = targetLines[targetLines.length - 1];
      var endOff = S.lineOffsets[lastLine] + S.lines[lastLine].length;
      ta.setSelectionRange(firstOff, endOff);
      updateCaretAndMatcher();
      renderVirtualViewport(true);
      if (host.onDirtyChange) host.onDirtyChange(true);
      scheduleFastLint();
      return true;
    }

    function duplicateLines(dir) {
      if (!ta || !S.editable) return false;
      autoUnfoldSelectionIfNeeded();
      pushUndoSnapshot(true);
      var s0 = ta.selectionStart || 0;
      var e0 = ta.selectionEnd || s0;
      var l0 = offsetToLineCol(s0).line;
      var l1 = offsetToLineCol(e0).line;
      if (e0 > s0 && offsetToLineCol(e0).col === 0 && l1 > l0) l1--;
      var chunk = S.lines.slice(l0, l1 + 1);
      var arr = S.lines.slice();
      Array.prototype.splice.apply(arr, [l1 + 1, 0].concat(chunk));
      var nextTxt = arr.join('\n');
      ta.value = nextTxt;
      S.multiCursors = [];
      rebuildFullModel(nextTxt);
      S.canonicalBackup = nextTxt;
      var targetStartLine = (dir > 0) ? (l1 + 1) : l0;
      var targetEndLine = targetStartLine + chunk.length - 1;
      var newSelS = S.lineOffsets[targetStartLine] + Math.min(S.lines[targetStartLine].length, offsetToLineCol(s0).col);
      var newSelE = (s0 === e0)
        ? newSelS
        : (S.lineOffsets[targetEndLine] + S.lines[targetEndLine].length);
      ta.setSelectionRange(newSelS, newSelE);
      updateCaretAndMatcher();
      renderVirtualViewport(true);
      if (host.onDirtyChange) host.onDirtyChange(true);
      scheduleFastLint();
      return true;
    }

    function deleteLines() {
      if (!ta || !S.editable) return false;
      autoUnfoldSelectionIfNeeded();
      pushUndoSnapshot(true);
      var lineMap = Object.create(null);
      if (S.multiCursors.length > 1) {
        for (var i = 0; i < S.multiCursors.length; i++) {
          var mc = S.multiCursors[i];
          var ml0 = offsetToLineCol(Math.min(mc.anchor, mc.head)).line;
          var ml1 = offsetToLineCol(Math.max(mc.anchor, mc.head)).line;
          for (var m = ml0; m <= ml1; m++) lineMap[m] = true;
        }
      } else {
        var s0 = ta.selectionStart || 0;
        var e0 = ta.selectionEnd || s0;
        var l0 = offsetToLineCol(s0).line;
        var l1 = offsetToLineCol(e0).line;
        if (e0 > s0 && offsetToLineCol(e0).col === 0 && l1 > l0) l1--;
        for (var l = l0; l <= l1; l++) lineMap[l] = true;
      }
      var firstDeleted = Math.min.apply(null, Object.keys(lineMap).map(function (x) { return parseInt(x, 10); }));
      var savedCol = S.caretCol;
      var kept = [];
      for (var r = 0; r < S.lines.length; r++) {
        if (!lineMap[r]) kept.push(S.lines[r]);
      }
      if (!kept.length) kept.push('');
      var nextTxt = kept.join('\n');
      ta.value = nextTxt;
      S.multiCursors = [];
      rebuildFullModel(nextTxt);
      S.canonicalBackup = nextTxt;
      var nextLine = Math.max(0, Math.min(S.lines.length - 1, firstDeleted));
      var caretPos = S.lineOffsets[nextLine] + Math.min(S.lines[nextLine].length, savedCol);
      ta.setSelectionRange(caretPos, caretPos);
      updateCaretAndMatcher();
      renderVirtualViewport(true);
      if (host.onDirtyChange) host.onDirtyChange(true);
      scheduleFastLint();
      return true;
    }

    function formatBufferLocally(text, lang) {
      if (lang === 'json') {
        try {
          return JSON.stringify(JSON.parse(text), null, 2) + '\n';
        } catch (err) {}
      }
      var srcLines = String(text || '').split('\n');
      var out = [];
      var depth = 0;
      for (var i = 0; i < srcLines.length; i++) {
        var raw = srcLines[i];
        var trimmed = raw.trim();
        if (!trimmed) { out.push(''); continue; }
        if (lang === 'lua') {
          var noCmtL = trimmed.replace(/--.*$/, '').trim();
          var dedentNow = /^(end|until|else|elseif)\b/.test(noCmtL) || /^[}\]]/.test(noCmtL);
          if (dedentNow && depth > 0) depth--;
          var indStrL = '';
          for (var il = 0; il < depth; il++) indStrL += '  ';
          out.push(indStrL + trimmed);
          var opensL = (noCmtL.match(/\b(function|then|do|repeat)\b/g) || []).length +
                       (/^else\b/.test(noCmtL) ? 1 : 0) +
                       (noCmtL.match(/[{]/g) || []).length;
          var closesL = (noCmtL.match(/\b(end|until)\b/g) || []).length +
                        (noCmtL.match(/[}]/g) || []).length;
          if (/^(end|until)\b/.test(noCmtL) && closesL > 0) closesL--;
          if (/^[}]/.test(noCmtL) && closesL > 0) closesL--;
          depth = Math.max(0, depth + opensL - closesL);
        } else {
          var noCmtD = trimmed.replace(/\/\/.*$/, '').trim();
          var startsClose = /^[}\])]/.test(noCmtD);
          if (startsClose && depth > 0) depth--;
          var indStrD = '';
          for (var id = 0; id < depth; id++) indStrD += '  ';
          out.push(indStrD + trimmed);
          var delta = 0;
          var inQ = false;
          for (var c = 0; c < noCmtD.length; c++) {
            var ch = noCmtD.charCodeAt(c);
            if (ch === 34 && (c === 0 || noCmtD.charCodeAt(c - 1) !== 92)) { inQ = !inQ; continue; }
            if (inQ) continue;
            if (ch === 123 || ch === 91) delta++;
            else if (ch === 125 || ch === 93) delta--;
          }
          if (startsClose) delta++;
          depth = Math.max(0, depth + delta);
        }
      }
      return out.join('\n');
    }

    function applyFormattedBuffer(formattedText) {
      if (!ta || !S.editable) return false;
      var cleanFmt = String(formattedText || '').replace(/\r\n/g, '\n').replace(/\r/g, '\n');
      if (cleanFmt === ta.value) return false;
      pushUndoSnapshot(true);
      S.multiCursors = [];
      ta.value = cleanFmt;
      rebuildFullModel(cleanFmt);
      S.canonicalBackup = cleanFmt;
      var targetL = Math.max(1, Math.min(S.lines.length, S.formatSavedLine1 || 1));
      revealRange(targetL, targetL, { unfold: false, flash: false, col1Based: S.formatSavedCol1 || 1 });
      if (host.onDirtyChange) host.onDirtyChange(true);
      scheduleFastLint();
      return true;
    }

    function formatDocument() {
      if (!ta || !S.editable) return false;
      unfoldAll();
      updateCaretAndMatcher();
      S.formatSavedLine1 = projToPhysLine0(S.caretLine) + 1;
      S.formatSavedCol1 = S.caretCol + 1;
      var canon = getCanonicalText();
      var reqId = ++S.reqSeq;
      S.activeFormatReqId = reqId;
      if (S.formatFallbackTimer) clearTimeout(S.formatFallbackTimer);
      S.formatFallbackTimer = setTimeout(function () {
        if (S.activeFormatReqId !== reqId) return;
        S.activeFormatReqId = 0;
        applyFormattedBuffer(formatBufferLocally(canon, S.lang));
      }, 320);
      post({ cmd: 'codeIntelFormat', reqId: reqId, relPath: S.relPath, text: canon });
      return true;
    }

    function toggleWordWrap() {
      S.wordWrap = !S.wordWrap;
      if (wrap) wrap.classList.toggle('ci-word-wrap', S.wordWrap);
      renderVirtualViewport(true);
      toast('Word Wrap: ' + (S.wordWrap ? 'On' : 'Off'), 'info');
      return S.wordWrap;
    }

    function getSymbolAtCursor() {
      if (!ta) return null;
      var off = ta.selectionStart || 0;
      var wr = getWordRangeAtOffset(S.projText, off);
      if (wr && wr.word) {
        var lc = offsetToLineCol(wr.start);
        return {
          name: wr.word,
          start: wr.start,
          end: wr.end,
          vline: lc.line,
          col0: lc.col,
          physLine1: projToPhysLine0(lc.line) + 1,
          col1: lc.col + 1
        };
      }
      /* Also allow quoted asset slug under cursor */
      var curLC = offsetToLineCol(off);
      var ln = S.lines[curLC.line] || '';
      for (var i = 0; i < ln.length; i++) {
        var q = ln.charCodeAt(i);
        if (q !== 34 && q !== 39) continue;
        var j = i + 1;
        while (j < ln.length && ln.charCodeAt(j) !== q) { if (ln.charCodeAt(j) === 92) j++; j++; }
        if (curLC.col >= i && curLC.col <= j && j > i + 1) {
          var inner = ln.slice(i + 1, j);
          return {
            name: inner,
            start: S.lineOffsets[curLC.line] + i + 1,
            end: S.lineOffsets[curLC.line] + j,
            vline: curLC.line,
            col0: i + 1,
            physLine1: projToPhysLine0(curLC.line) + 1,
            col1: i + 2
          };
        }
        i = j;
      }
      return null;
    }

    function countLocalOccurrences(symName) {
      if (!symName) return 0;
      var txt = getCanonicalText();
      var isWord = /^[A-Za-z_][A-Za-z0-9_]*$/.test(symName);
      var cnt = 0, pos = 0;
      while (pos <= txt.length - symName.length) {
        var idx = txt.indexOf(symName, pos);
        if (idx === -1) break;
        var endI = idx + symName.length;
        if (!isWord || ((idx === 0 || !isIdentChar(txt.charCodeAt(idx - 1))) && (endI >= txt.length || !isIdentChar(txt.charCodeAt(endI))))) {
          cnt++;
        }
        pos = endI;
      }
      return cnt;
    }

    function requestRenamePreview() {
      if (!S.renameOpen || !elRenameInput || !elRenameMeta) return;
      var newVal = (elRenameInput.value || '').trim();
      if (!newVal) {
        elRenameMeta.className = 'ci-rename-meta';
        elRenameMeta.textContent = 'Enter a new identifier name and press Enter';
        return;
      }
      var approxLocal = countLocalOccurrences(S.renameOldName);
      elRenameMeta.className = 'ci-rename-meta';
      elRenameMeta.textContent = 'Renames ' + approxLocal + ' occurrence' + (approxLocal === 1 ? '' : 's') + ' across 1 file(s)...';
      var probeName = (newVal === S.renameOldName) ? (S.renameOldName + '_renamed') : newVal;
      var reqId = ++S.reqSeq;
      S.activeRenameReqId = reqId;
      post({
        cmd: 'codeIntelRename',
        reqId: reqId,
        relPath: S.relPath,
        text: getCanonicalText(),
        line: S.renamePhysLine1,
        col: S.renameCol1,
        newName: probeName,
        previewOnly: true
      });
    }

    function openRenamePopover() {
      if (!ta || !S.editable) {
        toast('This file is read-only.', 'warn');
        return false;
      }
      unfoldAll();
      updateCaretAndMatcher();
      var sym = getSymbolAtCursor();
      if (!sym || !sym.name) {
        toast('Place the cursor on an identifier or asset name to rename.', 'info');
        return false;
      }
      dismissOverlays();
      S.renameOpen = true;
      S.renameOldName = sym.name;
      S.renamePhysLine1 = sym.physLine1;
      S.renameCol1 = sym.col1;
      S.renameLocalStart = sym.start;
      S.renameLocalEnd = sym.end;

      var pt = caretScreenCoords(sym.vline, sym.col0);
      elRenameBox.style.left = Math.max(12, Math.min(window.innerWidth - 332, pt.x)) + 'px';
      elRenameBox.style.top = Math.max(12, Math.min(window.innerHeight - 96, pt.y + 4)) + 'px';
      elRenameBox.hidden = false;
      elRenameInput.value = sym.name;
      requestRenamePreview();
      setTimeout(function () {
        elRenameInput.focus();
        elRenameInput.select();
      }, 0);
      return true;
    }

    function commitRename() {
      if (!S.renameOpen || !elRenameInput || !S.editable) return false;
      var newVal = (elRenameInput.value || '').trim();
      if (!newVal || newVal === S.renameOldName) {
        closeRenamePopover(true);
        return false;
      }
      var reqId = ++S.reqSeq;
      S.activeRenameReqId = reqId;
      var oldSym = S.renameOldName;
      var ln1 = S.renamePhysLine1;
      var col1 = S.renameCol1;
      closeRenamePopover(true);
      post({
        cmd: 'codeIntelRename',
        reqId: reqId,
        relPath: S.relPath,
        text: getCanonicalText(),
        line: ln1,
        col: col1,
        newName: newVal,
        previewOnly: false
      });
      /* Fallback local rename if running standalone without host reply */
      setTimeout(function () {
        if (S.activeRenameReqId !== reqId || !ta) return;
        S.activeRenameReqId = 0;
        var cur = ta.value;
        var isWord = /^[A-Za-z_][A-Za-z0-9_]*$/.test(oldSym);
        var pat = oldSym.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        var re = new RegExp(isWord ? ('\\b' + pat + '\\b') : pat, 'g');
        var next = cur.replace(re, newVal);
        if (next !== cur) {
          pushUndoSnapshot(true);
          ta.value = next;
          rebuildFullModel(next);
          S.canonicalBackup = next;
          renderVirtualViewport(true);
          if (host.onDirtyChange) host.onDirtyChange(true);
          scheduleFastLint();
        }
      }, 450);
      return true;
    }

    function findAllReferences() {
      updateCaretAndMatcher();
      var sym = getSymbolAtCursor();
      var ln1 = sym ? sym.physLine1 : (projToPhysLine0(S.caretLine) + 1);
      var col1 = sym ? sym.col1 : (S.caretCol + 1);
      dismissOverlays();
      if (host.onFindReferences) {
        host.onFindReferences({
          relPath: S.relPath,
          text: getCanonicalText(),
          line: ln1,
          col: col1,
          symbol: sym ? sym.name : ''
        });
        return true;
      }
      return false;
    }

    /* ---------------------------------------------------------------------
     * Pointer Hit-Testing on Transparent Textarea
     * --------------------------------------------------------------------- */
    function pointerToLineCol(clientX, clientY) {
      if (!ta) return null;
      measureCharWidth();
      var rect = ta.getBoundingClientRect();
      var relY = clientY - rect.top + (ta.scrollTop || 0) - PAD_TOP;
      var relX = clientX - rect.left + (ta.scrollLeft || 0) - PAD_LEFT;
      var vline = Math.floor(relY / LINE_H);
      if (vline < 0 || vline >= S.lines.length) return null;
      var visCol = Math.max(0, relX / S.charWidth);
      var col = charColFromVisual(S.lines[vline], visCol);
      return { vline: vline, col: Math.min(S.lines[vline].length, col) };
    }

    function findNavigableTokenSpan(vline, col) {
      if (vline < 0 || vline >= S.lines.length) return null;
      var toks = S.tokenCache[vline];
      if (!toks) return null;
      for (var i = 0; i < toks.length; i++) {
        var t = toks[i];
        if (col >= t.s && col <= t.e &&
            (t.cls === 'hl-asset' || t.cls === 'hl-annot' || (S.lang === 'lua' && t.cls === 'hl-key'))) {
          return { line: vline, s: t.s, e: t.e };
        }
      }
      return null;
    }

    /* ---------------------------------------------------------------------
     * DOM Event Wiring
     * --------------------------------------------------------------------- */
    function bindEvents() {
      if (!ta) return;

      ta.addEventListener('beforeinput', function () {
        autoUnfoldSelectionIfNeeded();
        pushUndoSnapshot(false);
      });

      ta.addEventListener('input', function (e) {
        var normalized = ta.value.indexOf('\r') !== -1 ? ta.value.replace(/\r\n/g, '\n').replace(/\r/g, '\n') : ta.value;
        if (normalized !== ta.value) {
          var pos = ta.selectionStart || 0;
          ta.value = normalized;
          ta.setSelectionRange(pos, pos);
        }
        applyIncrementalEdit(normalized);
        if (host.onDirtyChange) host.onDirtyChange(true);
        scheduleFastLint();

        var data = (e && typeof e.data === 'string') ? e.data : '';
        if (data === '(' || data === ',') {
          triggerSignatureHelp();
        } else if (data === ')') {
          elSigHelp.hidden = true;
          S.sigOpen = false;
        }

        if (isInsideComment(S.lines[S.caretLine] || '', S.caretCol)) {
          closeAutocomplete();
          return;
        }
        if (data === '.' || data === ':' || data === '"' || data === '\'' || data === '/' || data === '{' ||
            (S.acOpen && /^[a-zA-Z0-9_]$/.test(data)) ||
            (/^[a-zA-Z_]$/.test(data) && S.caretCol >= 1)) {
          triggerAutocomplete(false);
        } else if (S.acOpen) {
          triggerAutocomplete(false);
        }
      });

      ta.addEventListener('scroll', function () {
        if (S.hoverOpen || S.acOpen || S.sigOpen || S.qfOpen) dismissOverlays();
        renderVirtualViewport(false);
      }, { passive: true });

      ta.addEventListener('keydown', function (e) {
        var ctrl = e.ctrlKey || e.metaKey;

        /* Popup navigation when #ciPopup or #ciQuickFixMenu is open */
        if (S.acOpen) {
          if (e.key === 'ArrowDown') {
            e.preventDefault();
            S.acIndex = (S.acIndex + 1) % S.acItems.length;
            renderAutocompletePopup();
            return;
          }
          if (e.key === 'ArrowUp') {
            e.preventDefault();
            S.acIndex = (S.acIndex - 1 + S.acItems.length) % S.acItems.length;
            renderAutocompletePopup();
            return;
          }
          if (e.key === 'Tab' || e.key === 'Enter') {
            e.preventDefault();
            commitAutocomplete(S.acIndex);
            return;
          }
          if (e.key === 'Escape') {
            e.preventDefault();
            e.stopPropagation();
            closeAutocomplete();
            return;
          }
        }

        if (S.qfOpen) {
          if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault();
            var d = e.key === 'ArrowDown' ? 1 : -1;
            S.qfIndex = (S.qfIndex + d + S.qfFixes.length) % S.qfFixes.length;
            var btns = elQuickFix.querySelectorAll('.ci-qf-btn');
            for (var bi = 0; bi < btns.length; bi++) btns[bi].classList.toggle('active', bi === S.qfIndex);
            return;
          }
          if (e.key === 'Enter') {
            e.preventDefault();
            executeQuickFix(S.qfIndex);
            return;
          }
          if (e.key === 'Escape') {
            e.preventDefault();
            e.stopPropagation();
            elQuickFix.hidden = true;
            S.qfOpen = false;
            return;
          }
        }

        if (e.key === 'Escape' && (S.sigOpen || S.hoverOpen || S.multiCursors.length > 1)) {
          if (S.sigOpen || S.hoverOpen) dismissOverlays();
          if (S.multiCursors.length > 1) {
            e.preventDefault();
            clearMultiCursors();
          }
          return;
        }

        /* F2 -> Rename Symbol Floating Popover */
        if (!ctrl && !e.altKey && !e.shiftKey && e.key === 'F2') {
          e.preventDefault();
          openRenamePopover();
          return;
        }

        /* Shift+F12 -> Find All References in Bottom Dock */
        if (!ctrl && !e.altKey && e.shiftKey && e.key === 'F12') {
          e.preventDefault();
          findAllReferences();
          return;
        }

        /* Multi-Cursor Shortcuts: Ctrl+D, Ctrl+Shift+L, Ctrl+Alt+Up, Ctrl+Alt+Down */
        if (ctrl && !e.altKey && !e.shiftKey && (e.key === 'd' || e.key === 'D')) {
          e.preventDefault();
          addNextOccurrence();
          return;
        }
        if (ctrl && !e.altKey && e.shiftKey && (e.key === 'l' || e.key === 'L')) {
          e.preventDefault();
          selectAllOccurrences();
          return;
        }
        if (ctrl && e.altKey && !e.shiftKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) {
          e.preventDefault();
          addCursorVertical(e.key === 'ArrowUp' ? -1 : 1);
          return;
        }

        /* VS Code Editing Shortcuts: Shift+Alt+Down/Up, Ctrl+Shift+K, Shift+Alt+F, Alt+Z */
        if (!ctrl && e.altKey && e.shiftKey && (e.key === 'ArrowDown' || e.key === 'ArrowUp') && S.editable) {
          e.preventDefault();
          duplicateLines(e.key === 'ArrowDown' ? 1 : -1);
          return;
        }
        if (ctrl && !e.altKey && e.shiftKey && (e.key === 'k' || e.key === 'K') && S.editable) {
          e.preventDefault();
          deleteLines();
          return;
        }
        if (!ctrl && e.altKey && e.shiftKey && (e.key === 'f' || e.key === 'F') && S.editable) {
          e.preventDefault();
          formatDocument();
          return;
        }
        if (!ctrl && e.altKey && !e.shiftKey && (e.key === 'z' || e.key === 'Z')) {
          e.preventDefault();
          toggleWordWrap();
          return;
        }

        /* Simultaneous Multi-Cursor Editing & Navigation when multiCursors.length > 1 */
        if (S.multiCursors.length > 1) {
          if (!ctrl && !e.altKey && (e.key === 'ArrowLeft' || e.key === 'ArrowRight' || e.key === 'ArrowUp' ||
                                     e.key === 'ArrowDown' || e.key === 'Home' || e.key === 'End')) {
            e.preventDefault();
            moveMultiCursors(e.key, e.shiftKey);
            return;
          }
          if (S.editable && !ctrl && !e.altKey) {
            var MC_PAIRS = { '{': '}', '(': ')', '[': ']', '"': '"', "'": "'" };
            if (e.key === 'Backspace') {
              e.preventDefault();
              applyMultiCursorEdits(function (c, idx, txt) {
                if (c.start < c.end) {
                  return { replaceStart: c.start, replaceEnd: c.end, insertText: '', primary: c.primary };
                }
                if (c.start <= 0) {
                  return { replaceStart: 0, replaceEnd: 0, insertText: '', primary: c.primary };
                }
                var lsB = txt.lastIndexOf('\n', c.start - 1) + 1;
                var preB = txt.slice(lsB, c.start);
                var delLen = (/^ +$/.test(preB) && preB.length >= 2 && preB.length % 2 === 0) ? 2 : 1;
                return { replaceStart: c.start - delLen, replaceEnd: c.start, insertText: '', primary: c.primary };
              }, false);
              return;
            }
            if (e.key === 'Delete') {
              e.preventDefault();
              applyMultiCursorEdits(function (c, idx, txt) {
                if (c.start < c.end) {
                  return { replaceStart: c.start, replaceEnd: c.end, insertText: '', primary: c.primary };
                }
                var re = Math.min(txt.length, c.end + 1);
                return { replaceStart: c.start, replaceEnd: re, insertText: '', primary: c.primary };
              }, false);
              return;
            }
            if (e.key === 'Enter') {
              e.preventDefault();
              applyMultiCursorEdits(function (c, idx, txt) {
                var lsE = txt.lastIndexOf('\n', Math.max(0, c.start - 1)) + 1;
                var preE = txt.slice(lsE, c.start);
                var indM = preE.match(/^[\t ]*/);
                var bInd = indM ? indM[0] : '';
                var pTrim = preE.trim();
                var opensB = /[{(]$/.test(pTrim) || /\b(then|do|else|repeat)$/.test(pTrim);
                var insE = '\n' + bInd + (opensB ? '  ' : '');
                return { replaceStart: c.start, replaceEnd: c.end, insertText: insE, primary: c.primary };
              }, true);
              return;
            }
            if (e.key === 'Tab') {
              e.preventDefault();
              if (!e.shiftKey) {
                applyMultiCursorEdits(function (c) {
                  return { replaceStart: c.start, replaceEnd: c.end, insertText: '  ', primary: c.primary };
                }, true);
              } else {
                var seenOutdentLine = Object.create(null);
                applyMultiCursorEdits(function (c, idx, txt) {
                  var lsT = txt.lastIndexOf('\n', Math.max(0, c.start - 1)) + 1;
                  if (seenOutdentLine[lsT]) {
                    return { replaceStart: c.start, replaceEnd: c.start, insertText: '', newRelAnchor: 0, newRelHead: c.end - c.start, primary: c.primary };
                  }
                  seenOutdentLine[lsT] = true;
                  var lead2 = txt.slice(lsT, Math.min(txt.length, lsT + 2));
                  var strip = lead2 === '  ' ? 2 : (lead2.charAt(0) === ' ' || lead2.charAt(0) === '\t' ? 1 : 0);
                  var cutStart = Math.min(c.end, lsT + strip);
                  var keptSlice = txt.slice(cutStart, c.end);
                  var relStart = Math.max(0, c.start - cutStart);
                  return {
                    replaceStart: lsT,
                    replaceEnd: c.end,
                    insertText: keptSlice,
                    newRelAnchor: relStart,
                    newRelHead: keptSlice.length,
                    primary: c.primary
                  };
                }, true);
              }
              return;
            }
            if (e.key.length === 1) {
              e.preventDefault();
              var chIn = e.key;
              applyMultiCursorEdits(function (c, idx, txt) {
                if (c.start < c.end && MC_PAIRS[chIn]) {
                  var wrapped = chIn + txt.slice(c.start, c.end) + MC_PAIRS[chIn];
                  return {
                    replaceStart: c.start,
                    replaceEnd: c.end,
                    insertText: wrapped,
                    newRelAnchor: 1,
                    newRelHead: wrapped.length - 1,
                    primary: c.primary
                  };
                }
                return { replaceStart: c.start, replaceEnd: c.end, insertText: chIn, primary: c.primary };
              }, false);
              return;
            }
          }
        }

        /* Ctrl+Space -> Trigger Autocomplete */
        if (ctrl && !e.altKey && (e.code === 'Space' || e.key === ' ')) {
          e.preventDefault();
          triggerAutocomplete(true);
          return;
        }

        /* Ctrl+. -> Quick Fix Menu */
        if (ctrl && !e.altKey && e.key === '.') {
          e.preventDefault();
          triggerQuickFix(S.caretLine);
          return;
        }

        /* F12 -> Go to Definition / Bidirectional Visual-Node Jump */
        if (!ctrl && !e.altKey && !e.shiftKey && e.key === 'F12') {
          e.preventDefault();
          triggerGoToDefinition();
          return;
        }

        /* Alt+ArrowLeft / Alt+ArrowRight -> Definition History Back / Forward */
        if (e.altKey && !ctrl && !e.shiftKey && e.key === 'ArrowLeft') {
          if (navigateBack()) e.preventDefault();
          return;
        }
        if (e.altKey && !ctrl && !e.shiftKey && e.key === 'ArrowRight') {
          if (navigateForward()) e.preventDefault();
          return;
        }

        /* VS Code Find / Replace / Go-to-Line */
        if (ctrl && !e.altKey && (e.key === 'f' || e.key === 'F')) {
          e.preventDefault();
          openFindBar(false);
          return;
        }
        if (ctrl && !e.altKey && (e.key === 'h' || e.key === 'H')) {
          e.preventDefault();
          openFindBar(true);
          return;
        }
        if (ctrl && !e.altKey && !e.shiftKey && (e.key === 'g' || e.key === 'G')) {
          e.preventDefault();
          if (host.onOpenGotoLine) {
            host.onOpenGotoLine();
          } else {
            var gval = window.prompt('Go to line (1-' + S.lines.length + '):', String(projToPhysLine0(S.caretLine) + 1));
            if (gval) {
              var gn = parseInt(gval, 10);
              if (gn >= 1) revealRange(gn, gn, { unfold: true, flash: true });
            }
          }
          return;
        }
        if (e.key === 'F3' && findState.open) {
          e.preventDefault();
          jumpFindMatch(e.shiftKey ? -1 : 1);
          return;
        }

        /* Per-file 250-step Undo / Redo */
        if (ctrl && !e.altKey && !e.shiftKey && (e.key === 'z' || e.key === 'Z')) {
          if (applyUndoRedo(false)) { e.preventDefault(); return; }
        }
        if (ctrl && !e.altKey && ((e.key === 'y' || e.key === 'Y') || (e.shiftKey && (e.key === 'z' || e.key === 'Z')))) {
          if (applyUndoRedo(true)) { e.preventDefault(); return; }
        }

        /* Ctrl+/ toggle line comment */
        if (ctrl && !e.altKey && e.key === '/' && S.editable) {
          e.preventDefault();
          toggleLineComment();
          return;
        }

        /* Alt+Up / Alt+Down move line(s) */
        if (e.altKey && !ctrl && !e.shiftKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown') && S.editable) {
          e.preventDefault();
          pushUndoSnapshot(true);
          var curL = S.caretLine;
          var tgtL = e.key === 'ArrowUp' ? curL - 1 : curL + 1;
          if (tgtL >= 0 && tgtL < S.lines.length) {
            var arr = S.lines.slice();
            var tmp = arr[curL]; arr[curL] = arr[tgtL]; arr[tgtL] = tmp;
            var nt = arr.join('\n');
            ta.value = nt;
            applyIncrementalEdit(nt);
            revealRange(projToPhysLine0(tgtL) + 1, projToPhysLine0(tgtL) + 1, { unfold: false, flash: false, col1Based: S.caretCol + 1 });
            if (host.onDirtyChange) host.onDirtyChange(true);
          }
          return;
        }

        /* Smart Enter auto-indent & {|} block split */
        if (e.key === 'Enter' && !ctrl && !e.altKey && S.editable) {
          e.preventDefault();
          pushUndoSnapshot(true);
          var ep = ta.selectionStart || 0, ee = ta.selectionEnd || ep;
          var et = ta.value;
          var elStart = et.lastIndexOf('\n', Math.max(0, ep - 1)) + 1;
          var curPrefix = et.slice(elStart, ep);
          var indentM = curPrefix.match(/^[\t ]*/);
          var baseInd = indentM ? indentM[0] : '';
          var nextCh = et[ee] || '';
          var prevTrim = curPrefix.trim();
          var opensBlock = /[{(]$/.test(prevTrim) || /\b(then|do|else|repeat)$/.test(prevTrim) || /\bfunction\s*[A-Za-z0-9_.:]*\s*\([^)]*\)$/.test(prevTrim);
          var ins;
          var caretOff;
          if (prevTrim.slice(-1) === '{' && nextCh === '}') {
            ins = '\n' + baseInd + '  \n' + baseInd;
            caretOff = baseInd.length + 3;
          } else {
            ins = '\n' + baseInd + (opensBlock ? '  ' : '');
            caretOff = ins.length;
          }
          ta.value = et.slice(0, ep) + ins + et.slice(ee);
          ta.setSelectionRange(ep + caretOff, ep + caretOff);
          applyIncrementalEdit(ta.value);
          if (host.onDirtyChange) host.onDirtyChange(true);
          return;
        }

        /* Auto-closing pairs with overtype and selection wrap */
        var PAIRS = { '{': '}', '(': ')', '[': ']', '"': '"', "'": "'" };
        var CLOSE_SET = { '}': 1, ')': 1, ']': 1, '"': 1, "'": 1 };
        if (!ctrl && !e.altKey && S.editable && (PAIRS[e.key] || CLOSE_SET[e.key])) {
          var pp = ta.selectionStart || 0, pe = ta.selectionEnd || pp;
          var pt = ta.value;
          if (pp === pe && CLOSE_SET[e.key] && pt[pp] === e.key && !(PAIRS[e.key] && pt[pp] !== e.key)) {
            e.preventDefault();
            ta.setSelectionRange(pp + 1, pp + 1);
            return;
          }
          if (PAIRS[e.key]) {
            e.preventDefault();
            pushUndoSnapshot(true);
            var selText = pt.slice(pp, pe);
            var closeCh = PAIRS[e.key];
            ta.value = pt.slice(0, pp) + e.key + selText + closeCh + pt.slice(pe);
            if (pp !== pe) ta.setSelectionRange(pp + 1, pe + 1);
            else ta.setSelectionRange(pp + 1, pp + 1);
            applyIncrementalEdit(ta.value);
            if (host.onDirtyChange) host.onDirtyChange(true);
            return;
          }
        }

        /* Multi-line 2-space soft Tab / Shift+Tab */
        if (e.key === 'Tab' && !ctrl && !e.altKey && S.editable) {
          e.preventDefault();
          pushUndoSnapshot(true);
          autoUnfoldSelectionIfNeeded();
          var pos = ta.selectionStart || 0;
          var end = ta.selectionEnd || pos;
          var cur = ta.value;
          if (pos === end && !e.shiftKey) {
            ta.value = cur.slice(0, pos) + '  ' + cur.slice(end);
            ta.setSelectionRange(pos + 2, pos + 2);
          } else {
            var ls2 = cur.lastIndexOf('\n', Math.max(0, pos - 1)) + 1;
            var le2 = cur.indexOf('\n', end);
            if (le2 < 0) le2 = cur.length;
            var lines2 = cur.slice(ls2, le2).split('\n').map(function (ln2) {
              if (e.shiftKey) return ln2.replace(/^( {1,2}|\t)/, '');
              return '  ' + ln2;
            }).join('\n');
            ta.value = cur.slice(0, ls2) + lines2 + cur.slice(le2);
            ta.setSelectionRange(ls2, ls2 + lines2.length);
          }
          applyIncrementalEdit(ta.value);
          if (host.onDirtyChange) host.onDirtyChange(true);
          return;
        }

        /* Paired-space Backspace inside leading indentation */
        if (e.key === 'Backspace' && !ctrl && !e.altKey && S.editable) {
          var bp = ta.selectionStart || 0, be = ta.selectionEnd || bp;
          if (bp === be && bp >= 2) {
            var bt = ta.value;
            var bls = bt.lastIndexOf('\n', bp - 1) + 1;
            var bpre = bt.slice(bls, bp);
            if (/^ +$/.test(bpre) && bpre.length % 2 === 0) {
              e.preventDefault();
              pushUndoSnapshot(false);
              ta.value = bt.slice(0, bp - 2) + bt.slice(bp);
              ta.setSelectionRange(bp - 2, bp - 2);
              applyIncrementalEdit(ta.value);
              if (host.onDirtyChange) host.onDirtyChange(true);
              return;
            }
          }
        }
      });

      ta.addEventListener('keyup', function (e) {
        if (e.key === 'ArrowLeft' || e.key === 'ArrowRight' || e.key === 'ArrowUp' ||
            e.key === 'ArrowDown' || e.key === 'Home' || e.key === 'End' || e.key === 'Backspace') {
          updateCaretAndMatcher();
          if (S.sigOpen) triggerSignatureHelp();
          renderVirtualViewport(true);
        }
      });

      ta.addEventListener('paste', function (e) {
        if (!S.editable || S.multiCursors.length <= 1) return;
        var clip = (e.clipboardData && e.clipboardData.getData) ? e.clipboardData.getData('text/plain') : '';
        if (!clip) return;
        e.preventDefault();
        var cleanClip = clip.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
        var clipLines = cleanClip.split('\n');
        var matchCount = (clipLines.length === S.multiCursors.length);
        applyMultiCursorEdits(function (c, idx) {
          var piece = matchCount ? clipLines[idx] : cleanClip;
          return { replaceStart: c.start, replaceEnd: c.end, insertText: piece, primary: c.primary };
        }, true);
      });

      ta.addEventListener('mousedown', function (e) {
        if (e.altKey && !(e.ctrlKey || e.metaKey) && e.button === 0) {
          var altHit = pointerToLineCol(e.clientX, e.clientY);
          if (altHit) {
            e.preventDefault();
            var altOff = S.lineOffsets[altHit.vline] + altHit.col;
            toggleCursorAtOffset(altOff);
            return;
          }
        }
        if (!e.altKey && e.button === 0 && S.multiCursors.length > 1) {
          S.multiCursors = [];
        }
        if ((e.ctrlKey || e.metaKey) && e.button === 0) {
          var hit = pointerToLineCol(e.clientX, e.clientY);
          if (hit) {
            e.preventDefault();
            triggerGoToDefinition(projToPhysLine0(hit.vline) + 1, hit.col + 1);
            return;
          }
        }
        if (S.qfOpen || S.hoverOpen || S.renameOpen) {
          elQuickFix.hidden = true; S.qfOpen = false;
          elHoverCard.hidden = true; S.hoverOpen = false;
          closeRenamePopover(false);
        }
      });

      ta.addEventListener('click', function () {
        updateCaretAndMatcher();
        renderVirtualViewport(true);
      });

      ta.addEventListener('mousemove', function (e) {
        var hit = pointerToLineCol(e.clientX, e.clientY);
        if (S.ctrlHeld && hit) {
          var span = findNavigableTokenSpan(hit.vline, hit.col);
          var changed = JSON.stringify(span) !== JSON.stringify(S.ctrlHoverSpan);
          S.ctrlHoverSpan = span;
          if (wrap) wrap.classList.toggle('ci-ctrl-navigable', !!span);
          if (changed) renderVirtualViewport(true);
        }

        if (S.hoverTimer) clearTimeout(S.hoverTimer);
        if (S.acOpen || !hit) return;
        var mx = e.clientX, my = e.clientY;
        S.hoverTimer = setTimeout(function () {
          if (S.acOpen) return;
          var card = buildClientHover(hit.vline, hit.col);
          if (card) {
            renderHoverCard(card, mx, my, hit.vline, hit.col);
          } else {
            /* Always query C++ hover docs even when client-side table has no entry */
            var reqId = ++S.reqSeq;
            S.activeHoverReqId = reqId;
            S.lastHoverCoords = { x: mx, y: my, vline: hit.vline };
            post({
              cmd: 'codeIntelHover',
              reqId: reqId,
              relPath: S.relPath,
              text: getCanonicalText(),
              line: projToPhysLine0(hit.vline) + 1,
              col: hit.col + 1
            });
          }
        }, 160);
      });

      ta.addEventListener('mouseleave', function () {
        if (S.hoverTimer) clearTimeout(S.hoverTimer);
        if (S.ctrlHoverSpan) {
          S.ctrlHoverSpan = null;
          if (wrap) wrap.classList.remove('ci-ctrl-navigable');
          renderVirtualViewport(true);
        }
      });

      /* Track Ctrl key for live navigable link cursor & underline */
      document.addEventListener('keydown', function (e) {
        if (e.key === 'Control' || e.key === 'Meta') S.ctrlHeld = true;
        if (e.altKey && !e.ctrlKey && e.key === 'ArrowLeft' && !byId('paneCode').hidden) {
          if (navigateBack()) e.preventDefault();
        } else if (e.altKey && !e.ctrlKey && e.key === 'ArrowRight' && !byId('paneCode').hidden) {
          if (navigateForward()) e.preventDefault();
        }
      });
      document.addEventListener('keyup', function (e) {
        if (e.key === 'Control' || e.key === 'Meta') {
          S.ctrlHeld = false;
          if (S.ctrlHoverSpan) {
            S.ctrlHoverSpan = null;
            if (wrap) wrap.classList.remove('ci-ctrl-navigable');
            renderVirtualViewport(true);
          }
        }
      });

      /* 4-Slot Interactive Gutter clicks */
      if (gut) {
        gut.addEventListener('click', function (e) {
          var row = e.target && e.target.closest ? e.target.closest('.ci-gut-row') : null;
          if (!row) return;
          var vline = parseInt(row.getAttribute('data-vline'), 10);
          var phys1 = parseInt(row.getAttribute('data-phys'), 10);
          var slotEl = e.target.closest('[data-slot]');
          var slot = slotEl ? slotEl.getAttribute('data-slot') : '';

          if (slot === 'd') {
            toggleFoldAtLine(vline);
            return;
          }
          if (slot === 'c' && slotEl.getAttribute('data-df-node')) {
            if (host.onJumpToVisualNode) {
              host.onJumpToVisualNode(slotEl.getAttribute('data-df-node'), slotEl.getAttribute('data-df-kind') || 'logic');
            }
            return;
          }
          if (slot === 'a') {
            if (slotEl.getAttribute('data-has-fix') === '1') {
              var rc = slotEl.getBoundingClientRect();
              triggerQuickFix(vline, rc.right + 4, rc.bottom);
              return;
            }
            if (S.lang === 'lua' && host.onToggleBreakpoint) {
              host.onToggleBreakpoint(phys1);
              renderVirtualViewport(true);
              return;
            }
          }
          revealRange(phys1, phys1, { unfold: false, flash: false });
        });
      }

      /* Stock & Decompiled Binary Read-Only Banner actions */
      stockBanner.addEventListener('click', function (e) {
        var binBtn = e.target && e.target.closest ? e.target.closest('[data-bin-view]') : null;
        if (binBtn) {
          setBinaryViewMode(binBtn.getAttribute('data-bin-view'));
          return;
        }
        var btn = e.target && e.target.closest ? e.target.closest('button') : null;
        if (!btn) return;
        if (btn.id === 'ciBtnStockBack') {
          navigateBack();
        } else if (btn.id === 'ciBtnCopyOverride' && S.stockMeta) {
          post({
            cmd: 'codeIntelCopyStockOverride',
            stockPath: S.stockMeta.stockPath,
            targetRelPath: S.stockMeta.overrideRelPath || ''
          });
        }
      });

      /* Sticky Scope Header click -> jump straight to opening scope line */
      elStickyScope.addEventListener('click', function (e) {
        var row = e.target && e.target.closest ? e.target.closest('[data-sticky-phys]') : null;
        if (!row) return;
        var phys1 = parseInt(row.getAttribute('data-sticky-phys'), 10);
        if (phys1 >= 1) revealRange(phys1, phys1, { unfold: false, flash: true });
      });

      /* 10px Overview Ruler click -> jump straight to clicked file position */
      elOverviewRuler.addEventListener('mousedown', function (e) {
        if (e.button !== 0) return;
        e.preventDefault();
        var rc = elOverviewRuler.getBoundingClientRect();
        if (rc.height <= 0) return;
        var ratio = Math.max(0, Math.min(1, (e.clientY - rc.top) / rc.height));
        var vline = Math.max(0, Math.min(S.lines.length - 1, Math.floor(ratio * S.lines.length)));
        var phys1 = projToPhysLine0(vline) + 1;
        revealRange(phys1, phys1, { unfold: false, flash: true });
      });

      /* Inline F2 Rename Popover wiring */
      if (elRenameInput) {
        elRenameInput.addEventListener('input', function () {
          if (S.renameTimer) clearTimeout(S.renameTimer);
          S.renameTimer = setTimeout(requestRenamePreview, 90);
        });
        elRenameInput.addEventListener('keydown', function (e) {
          if (e.key === 'Enter') { e.preventDefault(); commitRename(); }
          else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeRenamePopover(true); }
        });
      }
      if (byId('ciRenameCommitBtn')) {
        byId('ciRenameCommitBtn').addEventListener('click', commitRename);
      }

      /* Overlay mouse interactions */
      elPopup.addEventListener('mousedown', function (e) { e.preventDefault(); });
      elPopup.addEventListener('click', function (e) {
        var row = e.target.closest('[data-ac-idx]');
        if (row) commitAutocomplete(parseInt(row.getAttribute('data-ac-idx'), 10));
      });

      elQuickFix.addEventListener('mousedown', function (e) { e.preventDefault(); });
      elQuickFix.addEventListener('click', function (e) {
        var b = e.target.closest('[data-qf-idx]');
        if (b) executeQuickFix(parseInt(b.getAttribute('data-qf-idx'), 10));
      });

      elHoverCard.addEventListener('click', function (e) {
        var actBtn = e.target.closest('[data-hover-act]');
        if (!actBtn) return;
        var act = actBtn.getAttribute('data-hover-act');
        elHoverCard.hidden = true;
        S.hoverOpen = false;
        if (act === 'fix') {
          triggerQuickFix(S.hoverDiagLine >= 0 ? S.hoverDiagLine : S.caretLine);
        } else if (act === 'def' && S.hoverDefLink) {
          if (S.hoverDefLink.targetKind) handleResolvedDefinition(Object.assign({ ok: true }, S.hoverDefLink));
          else triggerGoToDefinition(S.hoverDefLink.line, S.hoverDefLink.col);
        }
      });

      document.addEventListener('mousedown', function (e) {
        if (S.acOpen && !popupShell.contains(e.target) && e.target !== ta) closeAutocomplete();
        if (S.qfOpen && !elQuickFix.contains(e.target)) { elQuickFix.hidden = true; S.qfOpen = false; }
        if (S.hoverOpen && !elHoverCard.contains(e.target) && e.target !== ta) { elHoverCard.hidden = true; S.hoverOpen = false; }
        if (S.renameOpen && !elRenameBox.contains(e.target)) closeRenamePopover(false);
      });

      if (typeof ResizeObserver !== 'undefined' && wrap) {
        new ResizeObserver(function () {
          measureCharWidth();
          renderVirtualViewport(true);
        }).observe(wrap);
      }
    }

    /* ---------------------------------------------------------------------
     * Host Message Handler & Public Lifecycle
     * --------------------------------------------------------------------- */
    function setDocument(relPath, text, opts) {
      var o = opts || {};
      dismissOverlays();
      S.relPath = String(relPath || '').replace(/\\/g, '/');
      S.category = o.category || 'text';
      S.editable = !!o.editable;
      S.stockMeta = o.stockMeta || null;
      S.binaryMeta = (!S.editable && o.binaryFormat)
        ? { binaryFormat: String(o.binaryFormat), size: o.byteSize || 0 }
        : null;
      S.binaryViewMode = 'decompiled';
      S.lang = detectLang(S.relPath, S.category, S.binaryMeta ? S.binaryMeta.binaryFormat : '');
      S.multiCursors = [];
      S.activeOccWord = '';
      S.occLineTicks = [];
      S.foldedSpans.length = 0;
      S.backendFastDiags = [];

      var clean = String(text == null ? '' : text).replace(/\r\n/g, '\n').replace(/\r/g, '\n');
      S.decompiledText = clean;
      S.hexText = o.hexPreview ? String(o.hexPreview).replace(/\r\n/g, '\n').replace(/\r/g, '\n') : '';
      S.canonicalBackup = clean;
      if (ta) {
        ta.value = clean;
        ta.readOnly = !S.editable;
        ta.scrollTop = 0;
        ta.scrollLeft = 0;
      }
      syncStockBanner();
      measureCharWidth();
      rebuildFullModel(clean);
      S.caretLine = 0;
      S.caretCol = 0;
      S.matchPair = computeBracketOrLuaMatch(0, 0);
      runClientFastLint();
      renderVirtualViewport(true);

      if (S.pendingReveal) {
        var pr = S.pendingReveal;
        S.pendingReveal = null;
        revealRange(pr.line, pr.line, { unfold: false, flash: true, col1Based: pr.col });
      }
    }

    function onHostMessage(msg) {
      if (!msg || typeof msg !== 'object') return;

      if (msg.kind === 'codeIntelBootstrapResult') {
        S.bootstrapSchema = msg.schema || null;
        if (S.bootstrapSchema) {
          if (Array.isArray(S.bootstrapSchema.archetypes)) {
            hydrateArchetypes(S.bootstrapSchema.archetypes);
          }
          if (Array.isArray(S.bootstrapSchema.renderParms)) {
            hydrateRenderParms(S.bootstrapSchema.renderParms);
          }
          if (typeof S.bootstrapSchema.superScriptClassCount === 'number') {
            S.superScriptClassCount = S.bootstrapSchema.superScriptClassCount;
          }
          if (typeof S.bootstrapSchema.customGrammarCount === 'number') {
            S.customGrammarCount = S.bootstrapSchema.customGrammarCount;
          }
          var apiMap = S.bootstrapSchema.luaApiTables;
          if (apiMap && typeof apiMap === 'object') {
            Object.keys(apiMap).forEach(function (k) {
              LUA_API_TABLES[k] = apiMap[k];
              LUA_NAMESPACES[k] = true;
            });
          }
          var hmMap = S.bootstrapSchema.handleMethods;
          if (hmMap && typeof hmMap === 'object') {
            Object.keys(hmMap).forEach(function (k) { HANDLE_METHODS[k] = hmMap[k]; });
          }
          var hpMap = S.bootstrapSchema.handleParents;
          if (hpMap && typeof hpMap === 'object') {
            Object.keys(hpMap).forEach(function (k) { HANDLE_PARENTS[k] = hpMap[k]; });
          }
        }
        if (S.lines && S.lines.length > 0) {
          S.tokenCache = new Array(S.lines.length);
          runClientFastLint();
          renderVirtualViewport(true);
        }
      }
      else if (msg.kind === 'codeIntelCompleteResult') {
        if (msg.reqId !== S.activeCompleteReqId) return;
        var res = msg.result || {};
        var backendItems = Array.isArray(res.items) ? res.items : [];
        if (backendItems.length > 0) {
          var normalized = backendItems.map(function (it) {
            return {
              label: it.label,
              insertText: it.insertText || it.label,
              kind: it.kind || 'field',
              tone: it.tone || 'blue',
              icon: it.icon || 'braces',
              detail: it.detail || '',
              doc: it.doc || '',
              realm: it.realm || '',
              badge: it.badge || '',
              fromBackend: true
            };
          });
          var prefix = typeof res.prefix === 'string' ? res.prefix : '';
          S.acItems = rankAndTrimItems(prefix, normalized.concat(S.clientAcItems), 40);
          if (Array.isArray(res.replaceCols) && res.replaceCols.length >= 2) {
            S.acReplaceStartCol = Math.max(0, res.replaceCols[0] - 1);
            S.acReplaceEndCol = Math.max(S.acReplaceStartCol, res.replaceCols[1] - 1);
          }
          S.acOpen = S.acItems.length > 0;
          renderAutocompletePopup();
        }
      }
      else if (msg.kind === 'codeIntelSigHelpResult') {
        if (msg.reqId !== S.activeSigReqId) return;
        var sres = msg.result || {};
        if (Array.isArray(sres.signatures) && sres.signatures.length > 0) {
          renderSignatureHelp(sres);
        }
      }
      else if (msg.kind === 'codeIntelHoverResult') {
        if (msg.reqId !== S.activeHoverReqId) return;
        var hres = msg.result || {};
        if (hres.found && S.lastHoverCoords) {
          if (!S.hoverOpen) {
            renderHoverCard({
              title: hres.title || '',
              subtitle: hres.subtitle || '',
              realm: hres.realm || '',
              body: hres.body || '',
              defLink: hres.defLink || null
            }, S.lastHoverCoords.x, S.lastHoverCoords.y, S.lastHoverCoords.vline, 0, true);
          } else {
            S.hoverDefLink = hres.defLink || S.hoverDefLink;
            var tEl = elHoverCard.querySelector('.ci-hover-title');
            if (tEl && hres.title) tEl.textContent = hres.title;
            var subEl = elHoverCard.querySelector('.ci-hover-sub');
            if (subEl && hres.subtitle) subEl.textContent = hres.subtitle;
            var bodyEl = elHoverCard.querySelector('.ci-hover-body');
            if (bodyEl && hres.body) bodyEl.textContent = hres.body;
            var headEl = elHoverCard.querySelector('.ci-hover-head');
            if (headEl && hres.realm) {
              var oldPill = headEl.querySelector('.ci-pill');
              if (oldPill) oldPill.remove();
              headEl.insertAdjacentHTML('beforeend', realmPillHtml({ realm: hres.realm }));
            }
          }
        }
      }
      else if (msg.kind === 'codeIntelDefResolved') {
        handleResolvedDefinition(msg.result || {});
      }
      else if (msg.kind === 'codeIntelStockLoaded') {
        if (msg.ok && host.onOpenStockInspect) {
          host.onOpenStockInspect(msg);
        } else if (msg.error) {
          toast(msg.error, 'warn');
        }
      }
      else if (msg.kind === 'codeIntelStockOverridden') {
        if (msg.ok && msg.relPath) {
          toast('Copied stock override to ' + msg.relPath, 'ok');
          if (host.onStockOverridden) host.onStockOverridden(msg);
        } else if (msg.error) {
          toast(msg.error, 'err');
        }
      }
      else if (msg.kind === 'codeIntelRigSymbolsResult') {
        var rr = msg.result || {};
        if (rr.ok) {
          S.rigSymbols = {
            joints: rr.joints || [],
            tags: rr.tags || [],
            submeshes: rr.submeshes || [],
            clips: rr.clips || []
          };
        }
      }
      else if (msg.kind === 'codeIntelFastDiags') {
        if (msg.reqId !== S.activeLintReqId || msg.relPath !== S.relPath) return;
        var rep = msg.report || {};
        S.backendFastDiags = Array.isArray(rep.diagnostics) ? rep.diagnostics : [];
        rebuildMergedDiagnostics();
      }
      else if (msg.kind === 'codeIntelFixApplied') {
        if (msg.ok && typeof msg.newText === 'string' && msg.relPath === S.relPath && ta) {
          S.foldedSpans.length = 0;
          var cleanFix = msg.newText.replace(/\r\n/g, '\n');
          ta.value = cleanFix;
          rebuildFullModel(cleanFix);
          S.canonicalBackup = cleanFix;
          if (host.onDirtyChange) host.onDirtyChange(!msg.saved);
          runClientFastLint();
          renderVirtualViewport(true);
          toast('Applied quick-fix.', 'ok');
        }
      }
      else if (msg.kind === 'codeIntelRenameResult') {
        var rres = msg.result || {};
        if (rres.previewOnly) {
          if (msg.reqId !== S.activeRenameReqId || !S.renameOpen || !elRenameMeta) return;
          if (rres.ok) {
            elRenameMeta.className = 'ci-rename-meta';
            elRenameMeta.textContent = rres.message ||
              ('Renames ' + (rres.editCount || 0) + ' occurrence' + (rres.editCount === 1 ? '' : 's') +
               ' across ' + (rres.fileCount || 1) + ' file(s)');
          } else {
            elRenameMeta.className = 'ci-rename-meta err';
            elRenameMeta.textContent = rres.message || 'Invalid symbol rename target';
          }
          return;
        }
        S.activeRenameReqId = 0;
        if (rres.ok) {
          if (typeof rres.activeBufferText === 'string' && ta && S.editable) {
            pushUndoSnapshot(true);
            var cleanRen = rres.activeBufferText.replace(/\r\n/g, '\n');
            S.multiCursors = [];
            S.foldedSpans.length = 0;
            ta.value = cleanRen;
            rebuildFullModel(cleanRen);
            S.canonicalBackup = cleanRen;
            runClientFastLint();
            renderVirtualViewport(true);
          }
          if (host.onRenameApplied) host.onRenameApplied(rres);
          toast(rres.message || ('Renamed `' + (rres.oldName || '') + '` to `' + (rres.newName || '') + '`.'), 'ok');
        } else if (rres.message) {
          toast(rres.message, 'warn');
        }
      }
      else if (msg.kind === 'codeIntelFormatResult') {
        if (msg.reqId !== S.activeFormatReqId) return;
        S.activeFormatReqId = 0;
        if (S.formatFallbackTimer) { clearTimeout(S.formatFallbackTimer); S.formatFallbackTimer = null; }
        var fres = msg.result || {};
        if (fres.ok && typeof fres.formattedText === 'string' && msg.relPath === S.relPath) {
          if (fres.changed !== false) {
            applyFormattedBuffer(fres.formattedText);
          }
        } else {
          applyFormattedBuffer(formatBufferLocally(getCanonicalText(), S.lang));
        }
      }
    }

    /* Self-contained 15,000-line zero-lag & FoldProjection invariant benchmark */
    function runVirtualBenchmark() {
      var savedSnap = {
        relPath: S.relPath,
        category: S.category,
        editable: S.editable,
        stockMeta: S.stockMeta,
        text: getCanonicalText()
      };

      var rows = ['api = 1', '-- @df:node bench_entry', 'local playable = require("playable")'];
      for (var i = 0; i < 4999; i++) {
        rows.push('local function wave_step_' + i + '(ply)');
        rows.push('  if net.is_host() then entity.spawn("entities/sentinel_striker", { x = ' + i + ', y = 0, z = 0 }) end');
        rows.push('end');
      }
      var bigLua = rows.join('\n');
      setDocument('scripts/bench_15k.lua', bigLua, { category: 'lua', editable: true });

      var domNodesInitial = hlSlice.querySelectorAll('.ci-line').length;

      /* Single-character edit at line 1, line 7500, and line 15000 */
      var editLines = [0, 7500, S.lines.length - 2];
      var maxEditMs = 0;
      for (var ei = 0; ei < editLines.length; ei++) {
        var eln = editLines[ei];
        var off = S.lineOffsets[eln] + 2;
        var mutated = S.projText.slice(0, off) + 'x' + S.projText.slice(off);
        ta.value = mutated;
        applyIncrementalEdit(mutated);
        if (S.lastEditMs > maxEditMs) maxEditMs = S.lastEditMs;
      }
      var canonBeforeFold = getCanonicalText();
      var foldedOk = toggleFoldAtLine(3);
      var projContainsMarker = ta.value.indexOf('[df-fold:') !== -1;
      var canonWhileFolded = getCanonicalText();
      var unfoldedOk = unfoldAll();
      var canonAfterUnfold = getCanonicalText();

      /* Multi-language lexer token class & DOOM 2016 custom extension check */
      var declSample = lexLineByLang('decl', 'type playable_demon // @df:section hero_rig', 0).tokens;
      var mapSample = lexLineByLang('map', '"classname" "info_snap_doorway"', 0).tokens;
      var fgaSample = lexLineByLang('fga', 'VF_FGA 16, 16, 16, -64.0, 64.0', 0).tokens;
      var jsonSample = lexLineByLang('json', '"snapmap-plus": "entities/demon.decl"', 0).tokens;
      var extCheckOk = detectLang('decls/md6def/imp.md6def') === 'decl' &&
                       detectLang('decls/particle/fire.prt') === 'decl' &&
                       detectLang('decls/fx/plasma.fx') === 'decl' &&
                       detectLang('decls/sound/roar.sndshd') === 'decl' &&
                       detectLang('strings/english.lang') === 'decl' &&
                       detectLang('rigs/imp.md6rig') === 'json';

      setDocument(savedSnap.relPath, savedSnap.text, {
        category: savedSnap.category,
        editable: savedSnap.editable,
        stockMeta: savedSnap.stockMeta
      });

      return {
        lineCount15k: rows.length,
        domLineCount: domNodesInitial,
        maxKeystrokeMs: Math.round(maxEditMs * 1000) / 1000,
        foldedOk: foldedOk && projContainsMarker && unfoldedOk,
        foldRoundtripIdentical: (canonWhileFolded === canonBeforeFold) &&
                                (canonAfterUnfold === canonBeforeFold) &&
                                (canonWhileFolded.indexOf('[df-fold:') === -1),
        multiLangLexOk: extCheckOk && declSample.length >= 3 && mapSample.length >= 2 &&
                        fgaSample.length >= 4 && jsonSample.length >= 2
      };
    }

    function getStats() {
      var gutEl = wrap ? wrap.querySelector('.ce-gutter') : null;
      return {
        lang: S.lang,
        relPath: S.relPath,
        isStock: !!S.stockMeta,
        binaryFormat: S.binaryMeta ? S.binaryMeta.binaryFormat : '',
        binaryViewMode: S.binaryMeta ? S.binaryViewMode : '',
        archetypeCount: ARCHETYPES.length,
        superScriptClassCount: S.superScriptClassCount,
        customGrammarCount: S.customGrammarCount,
        cursorCount: S.multiCursors.length > 1 ? S.multiCursors.length : 1,
        wordWrap: S.wordWrap,
        physicalLineCount: projToPhysLine0(Math.max(0, S.lines.length - 1)) + 1,
        projectedLineCount: S.lines.length,
        renderedDomLineCount: S.renderedDomLines,
        gutterWidthPx: gutEl ? Math.round(gutEl.getBoundingClientRect().width) : GUTTER_W,
        foldedSpanCount: S.foldedSpans.length,
        diagCount: S.mergedDiags.length,
        popupOpen: S.acOpen,
        popupCount: S.acOpen ? S.acItems.length : 0,
        sigHelpOpen: S.sigOpen,
        hoverOpen: S.hoverOpen,
        quickFixOpen: S.qfOpen,
        renameOpen: S.renameOpen,
        hasMatchPair: !!S.matchPair,
        navBackDepth: S.navBack.length,
        navFwdDepth: S.navFwd.length,
        lastEditMs: Math.round(S.lastEditMs * 1000) / 1000
      };
    }

    bindEvents();

    function applyDiagnosticFix(diag) {
      if (!diag || !diag.hasFix) return false;
      if (diag.verifyDiagIndex >= 0 && host.onApplyVerifyQuickFix) {
        unfoldAll();
        host.onApplyVerifyQuickFix(diag.verifyDiagIndex);
        return true;
      }
      if (diag.fix) {
        unfoldAll();
        post({
          cmd: 'codeIntelApplyFix',
          relPath: S.relPath,
          text: getCanonicalText(),
          fixJson: JSON.stringify(diag.fix)
        });
        return true;
      }
      return false;
    }

    return {
      setDocument: setDocument,
      getCanonicalText: getCanonicalText,
      getProjectedText: function () { return ta ? ta.value : S.projText; },
      getMergedDiagnostics: function () { return S.mergedDiags ? S.mergedDiags.slice() : []; },
      applyDiagnosticFix: applyDiagnosticFix,
      setVerifyDiagnostics: function (diags) {
        S.verifyDiags = Array.isArray(diags) ? diags : [];
        rebuildMergedDiagnostics();
      },
      onHostMessage: onHostMessage,
      triggerAutocomplete: triggerAutocomplete,
      triggerSignatureHelp: triggerSignatureHelp,
      triggerQuickFix: triggerQuickFix,
      triggerGoToDefinition: triggerGoToDefinition,
      showHoverAtLineCol: showHoverAtLineCol,
      commitAutocomplete: commitAutocomplete,
      navigateBack: navigateBack,
      navigateForward: navigateForward,
      toggleFoldAtLine: toggleFoldAtLine,
      unfoldAll: unfoldAll,
      undo: function () { return applyUndoRedo(false); },
      redo: function () { return applyUndoRedo(true); },
      openFind: function (rep) { openFindBar(!!rep); },
      addNextOccurrence: addNextOccurrence,
      selectAllOccurrences: selectAllOccurrences,
      addCursorAbove: function () { return addCursorVertical(-1); },
      addCursorBelow: function () { return addCursorVertical(1); },
      clearMultiCursors: clearMultiCursors,
      getCursorCount: function () { return S.multiCursors.length > 1 ? S.multiCursors.length : 1; },
      toggleLineComment: toggleLineComment,
      duplicateLines: duplicateLines,
      deleteLines: deleteLines,
      formatDocument: formatDocument,
      toggleWordWrap: toggleWordWrap,
      openRenamePopover: openRenamePopover,
      findAllReferences: findAllReferences,
      getSymbolAtCursor: getSymbolAtCursor,
      setBinaryViewMode: setBinaryViewMode,
      revealRange: revealRange,
      dismissOverlays: dismissOverlays,
      refresh: function () { measureCharWidth(); renderVirtualViewport(true); },
      runVirtualBenchmark: runVirtualBenchmark,
      getStats: getStats
    };
  }

  return {
    create: create,
    detectLang: detectLang,
    highlightTextBlockHtml: highlightTextBlockHtml,
    ARCHETYPES: ARCHETYPES,
    LUA_API_TABLES: LUA_API_TABLES
  };
})();
