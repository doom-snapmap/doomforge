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
   * Built-in Schema, 45 Rule-46/Graphics/Frontier Archetypes & Lua SDK Catalog
   * ------------------------------------------------------------------------- */
  var ARCHETYPES = [
    /* Level 1 Placeables (9) */
    { id: 'prop',             tone: 'blue',   icon: 'package',     group: 'Placeable', doc: 'Static or physics-enabled Toybox world prop.', keys: ['name', 'model', 'mesh', 'material', 'collision', 'toybox', 'icon', 'scale', 'health'] },
    { id: 'light',            tone: 'gold',   icon: 'sun',         group: 'Placeable', doc: 'Dynamic point or spot light placeable.', keys: ['name', 'color', 'intensity', 'radius', 'shadows', 'coneAngle', 'toybox'] },
    { id: 'trigger',          tone: 'teal',   icon: 'focus',       group: 'Placeable', doc: 'Spatial AABB trigger volume.', keys: ['name', 'bounds', 'filter', 'cooldown', 'script', 'toybox'] },
    { id: 'volume',           tone: 'teal',   icon: 'box',         group: 'Placeable', doc: 'Gameplay, clip, fog, or hazard spatial volume.', keys: ['name', 'bounds', 'mask', 'envDecl', 'soundEnv', 'toybox'] },
    { id: 'pickup',           tone: 'gold',   icon: 'gift',        group: 'Placeable', doc: 'Placeable item, armor, health, or custom pickup.', keys: ['name', 'model', 'respawnSec', 'pickupSound', 'script', 'toybox'] },
    { id: 'fx_emitter',       tone: 'violet', icon: 'sparkles',    group: 'Placeable', doc: 'Placeable particle / FX emitter tile.', keys: ['name', 'fxDecl', 'looping', 'startActive', 'scale', 'toybox'] },
    { id: 'door',             tone: 'module', icon: 'door-open',   group: 'Placeable', doc: 'Animated or sliding SnapMap doorway controller.', keys: ['name', 'model', 'openSound', 'closeSound', 'locked', 'speed', 'toybox'] },
    { id: 'hazard',           tone: 'rust',   icon: 'flame',       group: 'Placeable', doc: 'Environmental damage hazard emitter or surface.', keys: ['name', 'damageDecl', 'tickMs', 'fxDecl', 'bounds', 'toybox'] },
    { id: 'entity',           tone: 'violet', icon: 'braces',      group: 'Placeable', doc: 'General C++ idEntityDef Rule-46 wrapper.', keys: ['name', 'inherit', 'class', 'edit', 'script', 'toybox'] },

    /* Level 2 Domain Archetypes (9) */
    { id: 'enemy',            tone: 'rust',   icon: 'skull',       group: 'Domain',    doc: 'Custom skeletal AI demon with Enemy SDK brain and Toybox spawner.', keys: ['name', 'standin', 'mesh', 'skeleton', 'health', 'monsterType', 'script', 'projectileDecl', 'damageDecl', 'woundDecl', 'toybox', 'icon'] },
    { id: 'weapon',           tone: 'rust',   icon: 'crosshair',   group: 'Domain',    doc: 'Custom 1P/3P weapon with viewmodel clips, ballistics, and weapon mods.', keys: ['name', 'slot', 'handsModelMD6', 'thirdPersonMD6', 'ammo', 'clipSize', 'fireRate', 'pelletCount', 'spreadDeg', 'damageDecl', 'projectileDecl', 'viewmodel', 'mod', 'script'] },
    { id: 'logic_node',       tone: 'gold',   icon: 'workflow',    group: 'Domain',    doc: 'Custom SnapMap Toybox logic hexagon with typed inputs, outputs, and properties.', keys: ['name', 'description', 'icon', 'inputs', 'outputs', 'properties', 'script', 'toybox'] },
    { id: 'module',           tone: 'module', icon: 'layers',      group: 'Domain',    doc: 'Custom SnapMap 3D room module with AAS2 navmesh, portals, and lightmaps.', keys: ['name', 'source', 'mapFile', 'envDecl', 'soundEnv', 'navHulls', 'toybox', 'icon'] },
    { id: 'player_skin',      tone: 'violet', icon: 'shirt',       group: 'Domain',    doc: 'Custom 1P fp_hands and 3P 91-joint co-op player armor skin.', keys: ['name', 'fp_hands', 'tp_body', 'recolourMask', 'primaryTint', 'secondaryTint', 'wear'] },
    { id: 'hud',              tone: 'violet', icon: 'film',        group: 'Domain',    doc: 'Custom player visor HUD overlay and reactive Lua telemetry binding.', keys: ['name', 'aspect', 'movie', 'layoutJson', 'script'] },
    { id: 'crosshair',        tone: 'rust',   icon: 'target',      group: 'Domain',    doc: 'Custom weapon reticle sprite or vector crosshair.', keys: ['name', 'image', 'size', 'spreadScale', 'tint'] },
    { id: 'speech',           tone: 'teal',   icon: 'megaphone',   group: 'Domain',    doc: 'Voiceover bank, speaker portrait, and localized transmission cues.', keys: ['name', 'speaker', 'portrait', 'bank', 'subtitles', 'style'] },
    { id: 'episode',          tone: 'module', icon: 'map',         group: 'Domain',    doc: 'Multi-map campaign episode manifest and progression chain.', keys: ['name', 'maps', 'carryOverLoadout', 'codexUnlock'] },

    /* Graphics SDK Looks & Decls (10) */
    { id: 'layered',          tone: 'violet', icon: 'swatch-book', group: 'Graphics',  doc: 'Up to 4-layer height-blended PBR surface material (max 2 loose aux slots).', keys: ['albedo', 'normal', 'specular', 'smoothness', 'alphatest', 'twosided', 'layer1', 'layer2', 'layer3', 'tiling', 'heightContrast', 'color2'] },
    { id: 'particle',         tone: 'rust',   icon: 'flame',       group: 'Graphics',  doc: 'GPU/CPU particle stage material or sprite sheet look.', keys: ['albedo', 'emissive', 'softness', 'additive', 'frames', 'fps', 'color2'] },
    { id: 'distortion',       tone: 'blue',   icon: 'droplet',     group: 'Graphics',  doc: 'Screen-space heat haze, shockwave, or glass refraction look.', keys: ['normal', 'strength', 'fresnel', 'tint'] },
    { id: 'ribbon',           tone: 'violet', icon: 'spline',      group: 'Graphics',  doc: 'Beam, tracer, or motion-trail ribbon2 material look.', keys: ['albedo', 'width', 'scrollSpeed', 'emissiveGain', 'fadeTail'] },
    { id: 'softsurface',      tone: 'teal',   icon: 'cloud-fog',   group: 'Graphics',  doc: 'Subsurface / translucent organic or energy membrane look.', keys: ['albedo', 'normal', 'scatterColor', 'roughness', 'opacity'] },
    { id: 'recolourable',     tone: 'violet', icon: 'swatch-book', group: 'Graphics',  doc: '5-channel packed RGBA armor/weapon tint, glow, pattern, and wear shader.', keys: ['albedo', 'normal', 'specular', 'smoothness', 'mask', 'primaryTint', 'secondaryTint', 'emissiveGain', 'wearAmount'] },
    { id: 'sky',              tone: 'gold',   icon: 'sun',         group: 'Graphics',  doc: 'DeGamma-exact linear RGBA8 (srgb=0) sky dome shader.', keys: ['cubemap', 'equirect', 'linearRgba8', 'rotationDeg', 'sunDir', 'sunColor', 'sunIntensity'] },
    { id: 'effect',           tone: 'violet', icon: 'sparkles',    group: 'Graphics',  doc: 'Multi-stage composite FX declaration (15 stage kinds + temporal evaluators).', keys: ['light', 'decal', 'shake', 'flash', 'screen', 'blur', 'focus', 'flare', 'trail', 'model', 'sound', 'glow', 'environment', 'wind', 'particles', 'pulse', 'flicker', 'fade', 'curve'] },
    { id: 'environment',      tone: 'teal',   icon: 'cloud-fog',   group: 'Graphics',  doc: 'Post-process exposure, bloom, filmic color grade, and distance/height fog.', keys: ['exposureEv', 'bloomStrength', 'bloomThreshold', 'vignette', 'distFogDensity', 'distFogColor', 'heightFogDensity', 'saturation', 'contrast'] },
    { id: 'wound',            tone: 'rust',   icon: 'heart-crack', group: 'Graphics',  doc: 'Locational gore wound sphere, blood FX, and submesh Swap/Hide rules.', keys: ['joint', 'radius', 'offset', 'hideSubmesh', 'showSubmesh', 'fxDecl', 'usewoundclip'] },

    /* Phase 8 Frontier Archetypes (17) */
    { id: 'playable_demon',   tone: 'rust',   icon: 'skull',       group: 'Frontier',  doc: 'Studio 1: Playable demon or custom 3P avatar with spring-arm camera and ability bar.', keys: ['name', 'stockClass', 'md6Decl', 'hullSize', 'eyeHeight', 'thirdPersonCam', 'controls', 'possession', 'script', 'toybox'] },
    { id: 'vehicle',          tone: 'blue',   icon: 'navigation',  group: 'Frontier',  doc: 'Studio 1: Rideable vehicle rig with 1P cockpit / 3P boom cam and safe dismount hulls.', keys: ['name', 'md6Decl', 'hullSize', 'thirdPersonCam', 'cockpit1pCam', 'controls', 'dismountOffsets', 'script', 'toybox'] },
    { id: 'turret',           tone: 'rust',   icon: 'crosshair',   group: 'Frontier',  doc: 'Studio 1: Player-mountable or autonomous AI turret with yaw/pitch sector clamps.', keys: ['name', 'md6Decl', 'mountable', 'autonomousAI', 'faction', 'yawLimitDeg', 'pitchLimitDeg', 'barrelJoints', 'overheatShots', 'dismountOffsets', 'script'] },
    { id: 'equipment',        tone: 'rust',   icon: 'bomb',        group: 'Frontier',  doc: 'Studio 2: 1P tactical throwable grenade, siphon, mine, or deployable gadget.', keys: ['name', 'tossAnim', 'throwSpeed', 'upwardBias', 'maxBounces', 'restitution', 'fuseMs', 'cooldownSec', 'payloadEffect', 'payloadDamage'] },
    { id: 'powerup',          tone: 'gold',   icon: 'zap',         group: 'Frontier',  doc: 'Studio 2: Placeable status-effect powerup orb/artifact with screen FX and audio.', keys: ['name', 'statusEffectDecl', 'durationMs', 'respawnSec', 'model', 'pickupSound', 'toybox'] },
    { id: 'status_effect',    tone: 'gold',   icon: 'activity',    group: 'Frontier',  doc: 'Studio 2: Any of the 18 C++ idStatusEffect classes with mutual-exclusion rules.', keys: ['name', 'cppClass', 'durationMs', 'stackLimit', 'damageMultiplier', 'speedMultiplier', 'incomingDamageScale', 'restrictedEffects', 'screenFxDecl', 'runningOutLeadMs'] },
    { id: 'perk',             tone: 'gold',   icon: 'award',       group: 'Frontier',  doc: 'Studio 2: Slayer rune, Praetor suit upgrade, or jumpboots mobility modifier.', keys: ['name', 'slotCategory', 'doubleJumpZ', 'airControlScale', 'ledgeGrabSpeedScale', 'gloryKillRangeScale', 'equipmentCooldownScale'] },
    { id: 'loot_pool',        tone: 'green',  icon: 'gift',        group: 'Frontier',  doc: 'Studio 2: Glory-kill / chainsaw / death pinata loot drop table with low-HP curves.', keys: ['name', 'trigger', 'dropCountMin', 'dropCountMax', 'ejectionConeDeg', 'entries'] },
    { id: 'gui_terminal',     tone: 'violet', icon: 'monitor',     group: 'Frontier',  doc: 'Studio 3: Diegetic 3D touchscreen kiosk with gui_look_anchor, Zero-Flash cursor, or Bink2.', keys: ['name', 'carrierMesh', 'screenSurfaceMaterial', 'cameraAnchor', 'backend', 'canvasPx', 'cursorTheme', 'hotspots', 'videoBk2Path', 'script'] },
    { id: 'prefab_kit',       tone: 'module', icon: 'puzzle',      group: 'Frontier',  doc: 'Studio 3: Self-contained mod-backed gameplay kit (.sh_prefab.zip) with SHA-256 slice pins.', keys: ['name', 'kitId', 'category', 'entities', 'wiring', 'exposedProps', 'requiredRoots'] },
    { id: 'music_pack',       tone: 'teal',   icon: 'volume-2',    group: 'Frontier',  doc: 'Studio 4: Bar/beat-quantized multi-stem interactive combat music state machine.', keys: ['name', 'bpm', 'timeSignature', 'quantizeTransition', 'crossfadeMs', 'overrideStockPlayMusic', 'stems', 'intensityThresholds'] },
    { id: 'dialogue',         tone: 'teal',   icon: 'megaphone',   group: 'Frontier',  doc: 'Studio 4: Transmission cue sequence with 60 Hz voice amplitude and 11-locale subtitles.', keys: ['name', 'speakerId', 'portraitImage', 'transmissionStyle', 'lines'] },
    { id: 'subtitle_pack',    tone: 'blue',   icon: 'type',        group: 'Frontier',  doc: 'Studio 4: 11-language localized subtitle table synchronized over co-op net wire.', keys: ['name', 'defaultLocale', 'locales', 'cues'] },
    { id: 'codex_entry',      tone: 'gold',   icon: 'file-code',   group: 'Frontier',  doc: 'Studio 4: GUI 26 6-page Datapad lore Codex entry and placeable pickup.', keys: ['name', 'codexId', 'category', 'headerImage', 'pickupModel', 'pages', 'toybox'] },
    { id: 'atmosphere_theme', tone: 'teal',   icon: 'cloud-fog',   group: 'Frontier',  doc: 'Studio 5: Unified post-process grade, fog, DeGamma sky, weather particles, and soundEnv.', keys: ['name', 'postProcess', 'fog', 'sky', 'weather', 'reverb', 'zones'] },
    { id: 'squadmate',        tone: 'blue',   icon: 'users',       group: 'Frontier',  doc: 'Studio 6: Friendly AI botDef Marine squadmate with customizedArmor and stance orders.', keys: ['name', 'callsign', 'skillPreset', 'accuracy', 'leashDistUnits', 'reviveDownedPlayer', 'primaryWeaponDecl', 'armorCustomization', 'stanceOrders'] },
    { id: 'wave_director',    tone: 'rust',   icon: 'swords',      group: 'Frontier',  doc: 'Studio 6: 12-AI concurrency-safe Horde / Roguelike wave director logic-node tile.', keys: ['name', 'mode', 'maxConcurrentAI', 'maxHeavyTokens', 'dynamicPackDiscovery', 'waves', 'betweenWaveDraft', 'arcadeScoring'] }
  ];

  var ARCHETYPE_MAP = Object.create(null);
  for (var ai = 0; ai < ARCHETYPES.length; ai++) {
    ARCHETYPE_MAP[ARCHETYPES[ai].id] = ARCHETYPES[ai];
  }
  ARCHETYPE_MAP.fx = ARCHETYPE_MAP.effect;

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

  var LUA_API_TABLES = {
    on: {
      tone: 'gold', icon: 'zap', doc: 'Snapmap+ lifecycle, combat, UI, and co-op event hook registration.',
      members: [
        M('map_start', 'on.map_start(fn)', 'SERVER', 'nil', 'Fires once on the host when the map finishes loading.', [{ label: 'fn: fun()', doc: 'Host startup callback.' }]),
        M('tick', 'on.tick(fn)', 'SHARED', 'nil', 'Runs every simulation tick (dt in seconds).', [{ label: 'fn: fun(dt: number)', doc: 'Per-tick callback.' }]),
        M('client_tick', 'on.client_tick(fn)', 'CLIENT', 'nil', 'Runs every client presentation frame.', [{ label: 'fn: fun(dt: number)', doc: 'Client-only frame callback.' }]),
        M('hud_draw', 'on.hud_draw(fn)', 'CLIENT', 'nil', 'Client visor HUD and 3D cursor draw pass.', [{ label: 'fn: fun(dt: number)', doc: 'Client HUD draw callback.' }]),
        M('player_spawn', 'on.player_spawn(fn)', 'SERVER', 'nil', 'Fires when a Slayer or playable demon spawns.', [{ label: 'fn: fun(ply: Player)', doc: 'Spawned player handle.' }]),
        M('player_use', 'on.player_use(fn)', 'SERVER', 'nil', 'Fires when a player interacts with a usable entity.', [{ label: 'fn: fun(ply: Player, target: Entity)', doc: 'Player and target entity.' }]),
        M('ai_spawn', 'on.ai_spawn(fn)', 'SERVER', 'nil', 'Fires on host when an AI actor spawns.', [{ label: 'fn: fun(ai: AI)', doc: 'Spawned AI handle.' }]),
        M('ai_damaged', 'on.ai_damaged(fn)', 'SERVER', 'nil', 'Fires after damage is evaluated on an AI.', [{ label: 'fn: fun(ai: AI, attacker: Entity, parms: DamageView)', doc: 'Victim AI, attacker, and DamageView.' }]),
        M('ai_killed', 'on.ai_killed(fn)', 'SERVER', 'nil', 'Fires on host when an AI dies.', [{ label: 'fn: fun(ai: AI, killer: Entity)', doc: 'Killed AI and killer entity.' }]),
        M('weapon_fire', 'on.weapon_fire(fn)', 'SHARED', 'nil', 'Fires when a player discharges a weapon.', [{ label: 'fn: fun(ply: Player, wpn: Weapon)', doc: 'Firing player and weapon.' }]),
        M('projectile_hit', 'on.projectile_hit(fn)', 'SERVER', 'nil', 'Fires on host when a tracked projectile impacts.', [{ label: 'fn: fun(proj: Projectile, hitEnt: Entity)', doc: 'Projectile and impacted entity.' }]),
        M('before_loot_drop', 'on.before_loot_drop(fn)', 'SERVER', 'nil', 'Intercepts glory-kill / chainsaw pinata loot drops.', [{ label: 'fn: fun(victim: Actor, killer: Player)', doc: 'Victim actor and player.' }]),
        M('before_snapmap_action', 'on.before_snapmap_action(fn)', 'SERVER', 'nil', 'Intercepts stock SnapMap actions such as Play Music.', [{ label: 'fn: fun(actionName: string, args: table)', doc: 'Action name and arguments.' }])
      ]
    },
    entity: {
      tone: 'blue', icon: 'box', doc: 'World entity spawning, lookup, transforms, and lifecycle.',
      members: [
        M('spawn', 'entity.spawn(declPath, pos, angles?)', 'SERVER', 'Entity', 'Spawns an entity declaration on the authoritative host. Auto-freed on round teardown.', [
          { label: 'declPath: string', doc: 'Mod or stock entity decl path.' },
          { label: 'pos: Vec3', doc: 'World spawn coordinates {x, y, z}.' },
          { label: 'angles?: Vec3', doc: 'Optional Euler orientation.' }
        ]),
        M('find_by_name', 'entity.find_by_name(name)', 'SHARED', 'Entity', 'Finds an active entity by its targetname.', [{ label: 'name: string', doc: 'Entity target name.' }]),
        M('distance', 'entity.distance(a, b)', 'SHARED', 'number', 'Euclidean distance between two entities in game units.', [{ label: 'a: Entity', doc: 'First entity.' }, { label: 'b: Entity', doc: 'Second entity.' }]),
        M('remove', 'entity.remove(ent)', 'SERVER', 'nil', 'Safely despawns a world entity on the host.', [{ label: 'ent: Entity', doc: 'Target entity handle.' }])
      ]
    },
    player: {
      tone: 'gold', icon: 'user', doc: 'Player state, 3P camera, status effects, and cheatkeep-safe inventory.',
      members: [
        M('get', 'player.get(slotIndex)', 'SHARED', 'Player', 'Returns connected player by 1-based co-op slot (1..4).', [{ label: 'slotIndex: integer', doc: 'Player slot 1..4.' }]),
        M('local_player', 'player.local_player()', 'CLIENT', 'Player', 'Returns the local client player handle.', []),
        M('third_person_camera', 'player.third_person_camera(ply, opts)', 'SHARED', 'Camera', 'Configures spring-arm 3P camera boom for playable demons or vehicles.', [
          { label: 'ply: Player', doc: 'Target player.' },
          { label: 'opts: table', doc: '{ dist, rightOffset, upOffset, fov, collisionMargin }.' }
        ]),
        M('give_ammo_safe', 'player.give_ammo_safe(ply, ammoPool, count)', 'CHEATKEEP', 'boolean', 'Grants co-op loadout ammo without contaminating profile save slots.', [
          { label: 'ply: Player', doc: 'Target player.' },
          { label: 'ammoPool: string', doc: 'Whitelisted ammo/player/coop/loadout/* decl.' },
          { label: 'count: integer', doc: 'Ammo delta.' }
        ]),
        M('apply_status', 'player.apply_status(ply, statusDecl, durationMs?)', 'SERVER', 'StatusEffect', 'Applies one of the 18 C++ idStatusEffect declarations to a player.', [
          { label: 'ply: Player', doc: 'Target player.' },
          { label: 'statusDecl: string', doc: 'Status effect decl path.' },
          { label: 'durationMs?: integer', doc: 'Optional override duration in ms.' }
        ])
      ]
    },
    ai: {
      tone: 'rust', icon: 'skull', doc: 'AI perception, navigation, pain/stagger control, and targeting.',
      members: [
        M('active_count', 'ai.active_count()', 'SHARED', 'integer', 'Current active AI count against SnapMap 12-AI concurrency ceiling.', []),
        M('set_goal_pos', 'ai.set_goal_pos(actor, pos)', 'SERVER', 'boolean', 'Commands AAS2 pathfinding toward a 3D world destination.', [{ label: 'actor: AI', doc: 'AI handle.' }, { label: 'pos: Vec3', doc: 'Target world coordinates.' }]),
        M('set_pain', 'ai.set_pain(actor, painKind)', 'SERVER', 'nil', 'Triggers deterministic stagger, falter, or heavy pain reaction.', [{ label: 'actor: AI', doc: 'AI handle.' }, { label: 'painKind: string', doc: '"falter" | "heavy" | "stagger".' }]),
        M('has_los', 'ai.has_los(actor, target)', 'SHARED', 'boolean', 'Checks sightline trace between AI eye joint and target.', [{ label: 'actor: AI', doc: 'Observer AI.' }, { label: 'target: Entity', doc: 'Target entity.' }])
      ]
    },
    net: {
      tone: 'teal', icon: 'users', doc: '2-4 player co-op replication, host authority checks, and RPC wire.',
      members: [
        M('is_host', 'net.is_host()', 'SHARED', 'boolean', 'Returns true on the authoritative session host.', []),
        M('set_var', 'net.set_var(key, value)', 'SERVER', 'nil', 'Replicates a deterministic state variable from host to all clients.', [{ label: 'key: string', doc: 'Variable key.' }, { label: 'value: any', doc: 'Serializable value.' }]),
        M('get_var', 'net.get_var(key, defaultVal?)', 'SHARED', 'any', 'Reads a host-replicated state variable on any peer.', [{ label: 'key: string', doc: 'Variable key.' }, { label: 'defaultVal?: any', doc: 'Fallback value.' }]),
        M('send_to_host', 'net.send_to_host(channel, payload)', 'CLIENT', 'nil', 'Sends a client input or UI kiosk action to the host.', [{ label: 'channel: string', doc: 'RPC channel id.' }, { label: 'payload: table', doc: 'Compact RPC table.' }]),
        M('send_transmission', 'net.send_transmission(cueId, localeOpts?)', 'SERVER', 'nil', 'Broadcasts synchronized voiceover + 11-language subtitle cue to all peers.', [{ label: 'cueId: string', doc: 'Dialogue cue identifier.' }, { label: 'localeOpts?: table', doc: 'Optional speaker/style overrides.' }])
      ]
    },
    hud: {
      tone: 'violet', icon: 'film', doc: 'Visor HUD elements, ability cooldown slots, and Zero-Flash cursor hit-testing.',
      members: [
        M('register_ability', 'hud.register_ability(slot, opts)', 'CLIENT', 'HudElement', 'Binds ability icon, cooldown timer, and keycap to HUD slot 1..4.', [{ label: 'slot: integer', doc: 'Ability slot 1..4.' }, { label: 'opts: table', doc: '{ icon, label, cooldownSec, keycap }.' }]),
        M('show_message', 'hud.show_message(text, seconds?)', 'CLIENT', 'nil', 'Displays a visor notification banner on the local client.', [{ label: 'text: string', doc: 'Display string.' }, { label: 'seconds?: number', doc: 'Duration in seconds.' }]),
        M('cursor_hit_test', 'hud.cursor_hit_test(screenQuad, boundsPx)', 'CLIENT', 'boolean', 'Zero-Flash 3D touchscreen ray-quad cursor hit test.', [{ label: 'screenQuad: table', doc: '3D terminal screen quad.' }, { label: 'boundsPx: table', doc: '[x, y, w, h] hotspot.' }]),
        M('set_meter', 'hud.set_meter(id, ratio)', 'CLIENT', 'nil', 'Updates a named visor progress meter (0.0 .. 1.0).', [{ label: 'id: string', doc: 'Meter widget id.' }, { label: 'ratio: number', doc: 'Normalized value 0..1.' }])
      ]
    },
    ui: {
      tone: 'violet', icon: 'monitor', doc: '3D diegetic terminals, Zero-Flash cursor projection, and BSW v23 movies.',
      members: [
        M('set_cursor', 'ui.set_cursor(enabled, theme?)', 'CLIENT', 'nil', 'Enables Zero-Flash pure-Lua cursor for interactive 3D kiosks.', [{ label: 'enabled: boolean', doc: 'Cursor active flag.' }, { label: 'theme?: string', doc: '"uac_amber" | "argent_red" | "sentinel_teal".' }]),
        M('world_to_screen', 'ui.world_to_screen(worldPos)', 'CLIENT', 'Vec2', 'Projects 3D world coordinates onto normalized visor screen space.', [{ label: 'worldPos: Vec3', doc: 'World position.' }]),
        M('movie', 'ui.movie(bswfPath)', 'CLIENT', 'Movie', 'Loads a cooked BSW v23 .bswf movie handle.', [{ label: 'bswfPath: string', doc: 'Path under movies/*.bswf.' }]),
        M('open_codex', 'ui.open_codex(ply, codexDecl)', 'SERVER', 'nil', 'Opens GUI 26 6-page Datapad Codex modal for the target player.', [{ label: 'ply: Player', doc: 'Target player.' }, { label: 'codexDecl: string', doc: 'decls/codex/*.decl path.' }])
      ]
    },
    audio: {
      tone: 'teal', icon: 'volume-2', doc: 'Wwise v113 events, bar/beat stem crossfades, and spatial soundEnv zones.',
      members: [
        M('play', 'audio.play(eventName, posOrEnt?)', 'SHARED', 'Sound', 'Posts a Wwise sound event globally or attached to an entity/position.', [{ label: 'eventName: string', doc: 'play_* Wwise event.' }, { label: 'posOrEnt?: Entity|Vec3', doc: 'Emitter target.' }]),
        M('set_area_environment', 'audio.set_area_environment(zoneId, soundEnvDecl)', 'SHARED', 'nil', 'Assigns convolution reverb soundEnv decl to an acoustic zone.', [{ label: 'zoneId: string', doc: 'Zone identifier.' }, { label: 'soundEnvDecl: string', doc: 'decls/soundenv/*.decl path.' }]),
        M('crossfade_stem', 'audio.crossfade_stem(stemName, fadeMs, quantize?)', 'CLIENT', 'nil', 'Transitions interactive combat music stem on next bar or beat.', [{ label: 'stemName: string', doc: 'Target stem key.' }, { label: 'fadeMs: integer', doc: 'Crossfade duration ms.' }, { label: 'quantize?: string', doc: '"next_bar" | "next_beat" | "immediate".' }])
      ]
    },
    render: {
      tone: 'teal', icon: 'cloud-fog', doc: 'Dynamic renderParms, post-process environment areas, and lights.',
      members: [
        M('environment_area', 'render.environment_area(mins, maxs, envDecl, priority?)', 'SHARED', 'nil', 'Registers a nested-priority AABB post-process & fog transition volume.', [
          { label: 'mins: Vec3', doc: 'AABB minimum corner.' },
          { label: 'maxs: Vec3', doc: 'AABB maximum corner.' },
          { label: 'envDecl: string', doc: 'environments/*.decl path.' },
          { label: 'priority?: integer', doc: 'Nested override priority.' }
        ]),
        M('set_parm', 'render.set_parm(ent, parmName, value)', 'CLIENT', 'nil', 'Updates a per-entity material renderParm vector or scalar.', [{ label: 'ent: Entity', doc: 'Target entity.' }, { label: 'parmName: string', doc: 'renderParm name (e.g. "color2").' }, { label: 'value: number|table', doc: 'Scalar or RGBA table.' }])
      ]
    },
    bot: {
      tone: 'blue', icon: 'users', doc: 'Friendly AI botDef Marine squadmates and stance orders.',
      members: [
        M('add', 'bot.add(botDecl, pos, team?)', 'SERVER', 'AI', 'Spawns a friendly botDef Marine squadmate honoring 12-AI cap.', [{ label: 'botDecl: string', doc: 'decls/botdef/*.decl path.' }, { label: 'pos: Vec3', doc: 'Spawn origin.' }, { label: 'team?: string', doc: '"friendly" | "demon".' }]),
        M('remove', 'bot.remove(botEnt)', 'SERVER', 'nil', 'Removes an active bot squadmate cleanly.', [{ label: 'botEnt: AI', doc: 'Squadmate handle.' }]),
        M('set_order', 'bot.set_order(botEnt, order, target?)', 'SERVER', 'nil', 'Sets squadmate tactical order (follow_slayer, hold_point, focus_pinged_target).', [{ label: 'botEnt: AI', doc: 'Squadmate handle.' }, { label: 'order: string', doc: 'Stance order id.' }, { label: 'target?: Entity|Vec3', doc: 'Optional point or target.' }])
      ]
    },
    cmd: {
      tone: 'blue', icon: 'gamepad-2', doc: 'UserCmd button, move vector, and view-angle interception for vehicles/demons.',
      members: [
        M('read', 'cmd.read(ply)', 'SHARED', 'UserCmd', 'Reads current tick forward/right/up/buttons UserCmd state for a pilot.', [{ label: 'ply: Player', doc: 'Pilot player.' }]),
        M('consume_button', 'cmd.consume_button(ply, buttonName)', 'SERVER', 'boolean', 'Consumes an edge-triggered input button (Dash, SecondaryFire, Use).', [{ label: 'ply: Player', doc: 'Pilot player.' }, { label: 'buttonName: string', doc: 'Button name.' }])
      ]
    },
    playable: {
      tone: 'rust', icon: 'skull', doc: 'Phase 8 Playable Demon, Vehicle, Mind-Control Possession & Mountable Turret SDK kit.',
      members: [
        M('register_demon', 'playable.register_demon(id, spec)', 'SHARED', 'table', 'Registers a playable demon or custom 3P skeletal avatar class.', [{ label: 'id: string', doc: 'Archetype slug.' }, { label: 'spec: table', doc: '{ md6Decl, hullSize, eyeHeight, thirdPersonCam, abilities }.' }]),
        M('possess', 'playable.possess(ply, targetAi, opts?)', 'SERVER', 'boolean', 'Transfers player control into a target demon with safe Slayer body policy.', [{ label: 'ply: Player', doc: 'Controlling player.' }, { label: 'targetAi: AI', doc: 'Target demon handle.' }, { label: 'opts?: table', doc: '{ maxDurationSec, slayerBodyPolicy }.' }]),
        M('release_possession', 'playable.release_possession(ply, ejectImpulse?)', 'SERVER', 'nil', 'Restores Slayer hull deterministically on timer expiry, eject, or round reset.', [{ label: 'ply: Player', doc: 'Possessing player.' }, { label: 'ejectImpulse?: number', doc: 'Exit launch speed.' }]),
        M('mount_turret', 'playable.mount_turret(ply, turretEnt)', 'SERVER', 'boolean', 'Mounts player into a clamped yaw/pitch turret rig.', [{ label: 'ply: Player', doc: 'Player handle.' }, { label: 'turretEnt: Entity', doc: 'Turret entity.' }]),
        M('dismount_safe', 'playable.dismount_safe(ply, carrierEnt, offsets)', 'SERVER', 'Vec3', 'Tests 56x56x92u Slayer clearance boxes and dismounts without hull clipping.', [{ label: 'ply: Player', doc: 'Pilot player.' }, { label: 'carrierEnt: Entity', doc: 'Vehicle/turret.' }, { label: 'offsets: table', doc: 'Candidate local exit offsets.' }]),
        M('omni_roll', 'playable.omni_roll(ply, impulse, cooldownSec)', 'SERVER', 'boolean', 'Executes directional dodge/dash impulse along UserCmd move vector.', [{ label: 'ply: Player', doc: 'Pilot player.' }, { label: 'impulse: number', doc: 'Dash velocity.' }, { label: 'cooldownSec: number', doc: 'Cooldown seconds.' }]),
        M('parry_window', 'playable.parry_window(ply, durationMs, reflectMult)', 'SERVER', 'nil', 'Opens a timed melee/projectile deflection parry window.', [{ label: 'ply: Player', doc: 'Pilot player.' }, { label: 'durationMs: integer', doc: 'Window duration ms.' }, { label: 'reflectMult: number', doc: 'Reflected damage scale.' }])
      ]
    },
    frontier: {
      tone: 'gold', icon: 'sparkles', doc: 'Phase 8 unified helpers for Kiosks, Dynamic Music, Wave Director, and Loot.',
      members: [
        M('bind_kiosk', 'frontier.bind_kiosk(ent, kioskSpec)', 'SHARED', 'table', 'Attaches gui_look_anchor + Zero-Flash cursor hotspot dispatcher to a 3D terminal.', [{ label: 'ent: Entity', doc: 'Terminal carrier.' }, { label: 'kioskSpec: table', doc: 'Hotspots and signal handlers.' }]),
        M('start_wave_director', 'frontier.start_wave_director(spec)', 'SERVER', 'table', 'Starts 12-AI concurrency-governed Horde / Roguelike wave director.', [{ label: 'spec: table', doc: 'Wave budgets, token caps, and draft pool.' }]),
        M('roll_pinata_loot', 'frontier.roll_pinata_loot(poolSpec, playerHpPct)', 'SERVER', 'table', 'Evaluates HP-weighted Monte Carlo pinata loot fountain drops.', [{ label: 'poolSpec: table', doc: 'Loot pool table.' }, { label: 'playerHpPct: number', doc: 'Player health ratio 0..1.' }])
      ]
    },
    enemy: {
      tone: 'rust', icon: 'skull', doc: 'Enemy SDK custom demon registration, phases, attacks, and boss brains.',
      members: [
        M('register', 'enemy.register(declName, brainSpec)', 'SERVER', 'table', 'Registers a custom Enemy SDK state machine & combat brain.', [{ label: 'declName: string', doc: 'entities/*.decl slug.' }, { label: 'brainSpec: table', doc: 'States, cooldowns, and hooks.' }]),
        M('play_anim', 'enemy.play_anim(ai, clipAlias, rate?)', 'SERVER', 'nil', 'Plays an animWeb / MD6 clip alias on an enemy.', [{ label: 'ai: AI', doc: 'Enemy handle.' }, { label: 'clipAlias: string', doc: 'Animation alias.' }, { label: 'rate?: number', doc: 'Playback rate.' }]),
        M('set_phase', 'enemy.set_phase(ai, phaseNum)', 'SERVER', 'nil', 'Transitions boss enemy to a new combat phase.', [{ label: 'ai: AI', doc: 'Boss AI.' }, { label: 'phaseNum: integer', doc: 'Phase index.' }]),
        M('turret_class', 'enemy.turret_class(id, opts)', 'SERVER', 'table', 'Defines an autonomous or mountable turret actor archetype.', [{ label: 'id: string', doc: 'Turret id.' }, { label: 'opts: table', doc: 'Yaw/pitch limits and barrel joints.' }])
      ]
    },
    weapon: {
      tone: 'rust', icon: 'crosshair', doc: 'Weapon SDK custom fire modes, projectiles, charge meters, and alt-fire.',
      members: [
        M('spawn_projectile', 'weapon.spawn_projectile(ply, projDecl, speed?)', 'SERVER', 'Projectile', 'Fires a projectile decl from the active weapon muzzle socket.', [{ label: 'ply: Player', doc: 'Firing player.' }, { label: 'projDecl: string', doc: 'Projectile decl path.' }, { label: 'speed?: number', doc: 'Launch velocity.' }]),
        M('set_fire_rate', 'weapon.set_fire_rate(ply, scale)', 'SHARED', 'nil', 'Multiplies active weapon fire cadence.', [{ label: 'ply: Player', doc: 'Target player.' }, { label: 'scale: number', doc: 'Rate multiplier.' }])
      ]
    },
    combat: {
      tone: 'rust', icon: 'swords', doc: 'Combat SDK authoritative damage, splash AoE, and knockback.',
      members: [
        M('apply_damage', 'combat.apply_damage(target, amount, attacker?)', 'SERVER', 'nil', 'Applies authoritative damage on the host.', [{ label: 'target: Entity', doc: 'Victim entity.' }, { label: 'amount: number', doc: 'Damage points.' }, { label: 'attacker?: Entity', doc: 'Optional attacker.' }]),
        M('radius_damage', 'combat.radius_damage(origin, radius, amount, attacker?)', 'SERVER', 'nil', 'Triggers spherical AoE splash damage and impulse.', [{ label: 'origin: Vec3', doc: 'Blast center.' }, { label: 'radius: number', doc: 'Splash radius in units.' }, { label: 'amount: number', doc: 'Peak damage.' }, { label: 'attacker?: Entity', doc: 'Optional attacker.' }])
      ]
    },
    world: {
      tone: 'module', icon: 'layers', doc: 'World queries, raycasts, and room lockdown encounters.',
      members: [
        M('raycast', 'world.raycast(startPos, endPos, mask?)', 'SHARED', 'table', 'Performs 3D collision raycast returning { hit, pos, normal, entity }.', [{ label: 'startPos: Vec3', doc: 'Ray start.' }, { label: 'endPos: Vec3', doc: 'Ray end.' }, { label: 'mask?: integer', doc: 'Optional clip mask.' }]),
        M('time', 'world.time()', 'SHARED', 'number', 'Deterministic simulation clock in seconds.', [])
      ]
    },
    campaign: {
      tone: 'module', icon: 'map', doc: 'Campaign objectives, checkpoints, doors, and episode progression.',
      members: [
        M('set_objective', 'campaign.set_objective(text)', 'SERVER', 'nil', 'Updates active HUD objective tracker across all co-op peers.', [{ label: 'text: string', doc: 'Objective description.' }]),
        M('unlock_door', 'campaign.unlock_door(doorName)', 'SERVER', 'nil', 'Unlocks a named SnapMap or module doorway.', [{ label: 'doorName: string', doc: 'Door identifier.' }])
      ]
    }
  };

  /* Handle kind receiver methods (`:` colon calls) */
  var HANDLE_METHODS = {
    Entity: [
      M('pos', 'ent:pos()', 'SHARED', 'Vec3', 'Returns entity world position {x, y, z}.', []),
      M('set_pos', 'ent:set_pos(pos)', 'SERVER', 'nil', 'Teleports entity to world coordinates on the host.', [{ label: 'pos: Vec3', doc: 'Target world coordinates.' }]),
      M('angles', 'ent:angles()', 'SHARED', 'Vec3', 'Returns entity Euler angles {pitch, yaw, roll}.', []),
      M('is_valid', 'ent:is_valid()', 'SHARED', 'boolean', 'True while the engine entity handle remains live.', []),
      M('remove', 'ent:remove()', 'SERVER', 'nil', 'Despawns this entity on the host.', [])
    ],
    Actor: [
      M('health', 'act:health()', 'SHARED', 'number', 'Current actor hit points.', []),
      M('set_health', 'act:set_health(hp)', 'SERVER', 'nil', 'Sets actor hit points on the host.', [{ label: 'hp: number', doc: 'New health value.' }]),
      M('damage', 'act:damage(amount, attacker?)', 'SERVER', 'nil', 'Deals damage directly to this actor.', [{ label: 'amount: number', doc: 'Damage amount.' }, { label: 'attacker?: Entity', doc: 'Optional source.' }]),
      M('set_velocity', 'act:set_velocity(vel)', 'SERVER', 'nil', 'Overrides linear physics velocity vector.', [{ label: 'vel: Vec3', doc: 'Velocity in units/sec.' }])
    ],
    AI: [
      M('play_anim', 'ai:play_anim(clip, rate?)', 'SERVER', 'nil', 'Plays an animation clip on this AI.', [{ label: 'clip: string', doc: 'Clip alias.' }, { label: 'rate?: number', doc: 'Playback speed.' }]),
      M('set_target', 'ai:set_target(targetEnt)', 'SERVER', 'nil', 'Assigns combat target entity.', [{ label: 'targetEnt: Entity', doc: 'Target entity.' }]),
      M('stagger', 'ai:stagger(seconds?)', 'SERVER', 'nil', 'Forces a Glory-Kill stagger window.', [{ label: 'seconds?: number', doc: 'Stagger duration.' }])
    ],
    Player: [
      M('armor', 'ply:armor()', 'SHARED', 'number', 'Current player armor points.', []),
      M('set_armor', 'ply:set_armor(amount)', 'SERVER', 'nil', 'Sets player armor points on the host.', [{ label: 'amount: number', doc: 'Armor value.' }]),
      M('give_ammo', 'ply:give_ammo(pool, amount)', 'CHEATKEEP', 'boolean', 'Grants co-op safe ammo pool rounds.', [{ label: 'pool: string', doc: 'Ammo decl path.' }, { label: 'amount: integer', doc: 'Round count.' }]),
      M('teleport', 'ply:teleport(pos, angles?)', 'SERVER', 'nil', 'Teleports player cleanly without stuck-hull drift.', [{ label: 'pos: Vec3', doc: 'Destination.' }, { label: 'angles?: Vec3', doc: 'Optional view angles.' }])
    ],
    Sound: [
      M('amplitude', 'snd:amplitude()', 'CLIENT', 'number', 'Real-time 60 Hz RMS voiceover envelope (0.0 .. 1.0) for portrait visualizers.', []),
      M('stop', 'snd:stop(fadeMs?)', 'SHARED', 'nil', 'Stops sound playback with optional fade-out.', [{ label: 'fadeMs?: integer', doc: 'Fade ms.' }])
    ],
    DamageView: [
      M('amount', 'parms:amount()', 'SHARED', 'number', 'Evaluated damage amount.', []),
      M('set_amount', 'parms:set_amount(val)', 'SERVER', 'nil', 'Scales or overrides incoming damage on the host.', [{ label: 'val: number', doc: 'New damage points.' }]),
      M('hit_joint', 'parms:hit_joint()', 'SHARED', 'string', 'Name of the skeleton bone struck by the hit.', [])
    ]
  };

  var HANDLE_PARENTS = {
    Player: ['Player', 'Actor', 'Entity'],
    AI: ['AI', 'Actor', 'Entity'],
    Actor: ['Actor', 'Entity'],
    Projectile: ['Entity'],
    Weapon: ['Entity'],
    Entity: ['Entity'],
    Sound: ['Sound'],
    DamageView: ['DamageView']
  };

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
   * Incremental Per-Line State-Machine Lexers (.decl, .lua, .map, .json, .fga)
   * ------------------------------------------------------------------------- */
  function detectLang(relPath, categoryHint) {
    var p = String(relPath || '').toLowerCase();
    if (/\.lua$/.test(p) || categoryHint === 'lua') return 'lua';
    if (/\.map$/.test(p)) return 'map';
    if (/\.fga$/.test(p)) return 'fga';
    if (/\.json$/.test(p) || categoryHint === 'json') return 'json';
    if (/\.decl$/.test(p) || categoryHint === 'decl' || p.indexOf('stock:') === 0) return 'decl';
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
        } else if (prevIdent === 'type' && ARCHETYPE_MAP[word]) {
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

    /* Mount flush stock read-only inspector banner, metric ruler, virtual slices, and floating overlays */
    var stockBanner = document.createElement('div');
    stockBanner.id = 'ciStockBanner';
    stockBanner.className = 'ci-stock-banner';
    stockBanner.hidden = true;
    if (wrap) wrap.insertBefore(stockBanner, wrap.firstChild);

    var hlSlice = document.createElement('div');
    hlSlice.className = 'ci-hl-slice';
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

    var S = {
      relPath: '',
      category: 'text',
      lang: 'text',
      editable: false,
      stockMeta: null,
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
      rigSymbols: { joints: [], tags: [], submeshes: [], clips: [] },

      /* RPC correlation & timers */
      reqSeq: 1,
      activeCompleteReqId: 0,
      activeSigReqId: 0,
      activeHoverReqId: 0,
      activeLintReqId: 0,
      lintTimer: null,
      hoverTimer: null,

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

    function updateCaretAndMatcher() {
      if (!ta) return;
      var lc = offsetToLineCol(ta.selectionStart || 0);
      S.caretLine = lc.line;
      S.caretCol = lc.col;
      S.matchPair = computeBracketOrLuaMatch(lc.line, lc.col);
      var physLn1 = projToPhysLine0(lc.line) + 1;
      if (host.onCursorChange) host.onCursorChange(physLn1, lc.col + 1);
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

          var lineClasses = 'ci-line';
          if (v === S.caretLine) lineClasses += ' ci-active-line';
          if (v === S.flashLine) lineClasses += ' ci-flash-line';
          hlHtml += '<div class="' + lineClasses + '" data-vline="' + v + '">' +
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

        hlSlice.innerHTML = hlHtml;
        gutSlice.innerHTML = gutHtml;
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
        'renderParms', 'renderProg', 'stageprogram', 'alphatest', 'twosided', 'color2', 'baseglow',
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
          var ak = ARCHETYPE_MAP[m[1]].keys;
          for (var j = 0; j < ak.length; j++) valid[ak[j]] = true;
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

          /* Check unknown `type <archetype>` */
          var tm = noCmt.match(/^\s*type\s+([a-zA-Z0-9_]+)\s*$/);
          if (tm && !ARCHETYPE_MAP[tm[1]]) {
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
      function addList(arr, source) {
        if (!Array.isArray(arr)) return;
        for (var i = 0; i < arr.length; i++) {
          var d = arr[i];
          if (source === 'verify' && d.file) {
            var df = String(d.file).replace(/\\/g, '/').toLowerCase();
            var cur = S.relPath.toLowerCase();
            if (df !== cur) continue;
          }
          var key = (d.line || 1) + '|' + (d.code || '') + '|' + (d.message || '');
          if (seen[key]) continue;
          seen[key] = true;
          merged.push({
            severity: d.severity || 'warning',
            code: d.code || '',
            line: d.line || 1,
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

    function buildClientCompletions(line0, col0) {
      var ln = S.lines[line0] || '';
      var before = ln.slice(0, col0);
      var items = [];
      var st = host.getState ? host.getState() : {};
      var modFiles = st.files || [];
      var stockList = (st.stockItems && st.stockItems.length) ? st.stockItems : STOCK_ASSET_FALLBACKS;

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

        /* 3. Active archetype & decl folder fields */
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
      var x = rect.left + PAD_LEFT + col0 * S.charWidth - (ta.scrollLeft || 0);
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
      var shellW = 340 + 284;
      var left = pt.x;
      if (left + shellW > window.innerWidth - 12) {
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
      var item = S.acItems[idx];
      var ins = item.insertText != null ? String(item.insertText) : String(item.label);
      var lineStart = S.lineOffsets[S.acReplaceLine] || 0;
      var repStart = lineStart + S.acReplaceStartCol;
      var repEnd = lineStart + S.acReplaceEndCol;
      var cur = ta.value;
      var next = cur.slice(0, repStart) + ins + cur.slice(repEnd);
      var nextCaret = repStart + ins.length;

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

    function renderHoverCard(card, clientX, clientY, viewLine, col0) {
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
        diagHtml += '<div class="ci-hover-diag' + (diags[i].severity === 'error' ? ' err' : '') + '">' +
          esc(diags[i].message) + '</div>';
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

    function showHoverAtLineCol(line1Based, col1Based) {
      var vline = physToProjLine0(Math.max(0, (line1Based || 1) - 1));
      var col0 = Math.max(0, (col1Based || 1) - 1);
      var card = buildClientHover(vline, col0);
      var pt = caretScreenCoords(vline, col0);
      renderHoverCard(card, pt.x, pt.y, vline, col0);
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

    function syncStockBanner() {
      if (!wrap || !stockBanner) return;
      if (!S.stockMeta) {
        stockBanner.hidden = true;
        wrap.classList.remove('ci-has-banner');
        return;
      }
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
          (sm.size ? ' (' + Number(sm.size) + ' B)' : '') + '</span>' +
        overrideBtn;
      stockBanner.hidden = false;
      wrap.classList.add('ci-has-banner');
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

    function dismissOverlays() {
      closeAutocomplete();
      elSigHelp.hidden = true;
      S.sigOpen = false;
      elHoverCard.hidden = true;
      S.hoverOpen = false;
      elQuickFix.hidden = true;
      S.qfOpen = false;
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
      var col = Math.max(0, Math.floor(relX / S.charWidth));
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

        if (data === '.' || data === ':' || data === '"' || data === '/' || data === '{' ||
            (S.acOpen && /^[a-zA-Z0-9_]$/.test(data)) ||
            (/^[a-zA-Z_]$/.test(data) && S.caretCol >= 2)) {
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

        if (e.key === 'Escape' && (S.sigOpen || S.hoverOpen)) {
          dismissOverlays();
          return;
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

        /* Clean 2-space soft Tab indentation inside editable files */
        if (e.key === 'Tab' && !ctrl && !e.altKey && !e.shiftKey && S.editable) {
          e.preventDefault();
          autoUnfoldSelectionIfNeeded();
          var pos = ta.selectionStart || 0;
          var end = ta.selectionEnd || pos;
          var cur = ta.value;
          ta.value = cur.slice(0, pos) + '  ' + cur.slice(end);
          ta.setSelectionRange(pos + 2, pos + 2);
          applyIncrementalEdit(ta.value);
          if (host.onDirtyChange) host.onDirtyChange(true);
          return;
        }
      });

      ta.addEventListener('keyup', function (e) {
        if (e.key === 'ArrowLeft' || e.key === 'ArrowRight' || e.key === 'ArrowUp' ||
            e.key === 'ArrowDown' || e.key === 'Home' || e.key === 'End') {
          updateCaretAndMatcher();
          renderVirtualViewport(true);
        }
      });

      ta.addEventListener('mousedown', function (e) {
        if ((e.ctrlKey || e.metaKey) && e.button === 0) {
          var hit = pointerToLineCol(e.clientX, e.clientY);
          if (hit) {
            e.preventDefault();
            triggerGoToDefinition(projToPhysLine0(hit.vline) + 1, hit.col + 1);
            return;
          }
        }
        if (S.qfOpen || S.hoverOpen) {
          elQuickFix.hidden = true; S.qfOpen = false;
          elHoverCard.hidden = true; S.hoverOpen = false;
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
          if (card) renderHoverCard(card, mx, my, hit.vline, hit.col);
        }, 280);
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

      /* Stock Read-Only Inspector Banner actions */
      stockBanner.addEventListener('click', function (e) {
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
      S.lang = detectLang(S.relPath, S.category);
      S.editable = !!o.editable;
      S.stockMeta = o.stockMeta || null;
      S.foldedSpans.length = 0;
      S.backendFastDiags = [];

      var clean = String(text == null ? '' : text).replace(/\r\n/g, '\n').replace(/\r/g, '\n');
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
        if (hres.found && S.hoverOpen && S.lastHoverCoords) {
          S.hoverDefLink = hres.defLink || S.hoverDefLink;
          elHoverCard.querySelector('.ci-hover-title').textContent = hres.title || '';
          var subEl = elHoverCard.querySelector('.ci-hover-sub');
          if (subEl && hres.subtitle) subEl.textContent = hres.subtitle;
          var bodyEl = elHoverCard.querySelector('.ci-hover-body');
          if (bodyEl && hres.body) bodyEl.textContent = hres.body;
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

      /* Multi-language lexer token class check (.decl, .lua, .map, .fga, .json) */
      var declSample = lexLineByLang('decl', 'type playable_demon // @df:section hero_rig', 0).tokens;
      var mapSample = lexLineByLang('map', '"classname" "info_snap_doorway"', 0).tokens;
      var fgaSample = lexLineByLang('fga', 'VF_FGA 16, 16, 16, -64.0, 64.0', 0).tokens;
      var jsonSample = lexLineByLang('json', '"snapmap-plus": "entities/demon.decl"', 0).tokens;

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
        multiLangLexOk: declSample.length >= 3 && mapSample.length >= 2 &&
                        fgaSample.length >= 4 && jsonSample.length >= 2
      };
    }

    function getStats() {
      var gutEl = wrap ? wrap.querySelector('.ce-gutter') : null;
      return {
        lang: S.lang,
        relPath: S.relPath,
        isStock: !!S.stockMeta,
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
        hasMatchPair: !!S.matchPair,
        navBackDepth: S.navBack.length,
        navFwdDepth: S.navFwd.length,
        lastEditMs: Math.round(S.lastEditMs * 1000) / 1000
      };
    }

    bindEvents();

    return {
      setDocument: setDocument,
      getCanonicalText: getCanonicalText,
      getProjectedText: function () { return ta ? ta.value : S.projText; },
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
      revealRange: revealRange,
      dismissOverlays: dismissOverlays,
      refresh: function () { measureCharWidth(); renderVirtualViewport(true); },
      runVirtualBenchmark: runVirtualBenchmark,
      getStats: getStats
    };
  }

  return {
    create: create,
    ARCHETYPES: ARCHETYPES,
    LUA_API_TABLES: LUA_API_TABLES
  };
})();
