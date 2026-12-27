/* ide_vscript.js -- Doomforge Phase 6 visual authoring for the right-dock Logic sub-tab:
 *  1. SnapMap branch-and-plug Logic Graph canvas (.studio/logic/*.graph.json): 20px snap grid,
 *     typed color-coded ports, cubic-bezier SVG wires, live compatibility and co-op realm checks,
 *     pan/zoom, box selection, delete, undo, Auto-Layout, Fit, and Compile Lua.
 *  2. AI / boss State Machine canvas (.studio/fsm/*.state.json): state cards with animation,
 *     cooldown, HP phase badge, Enemy SDK action rows, and prioritized transition arrows.
 *  3. Read-only Script Structure Overview for hand-authored scripts/*.lua without a sidecar.
 *  4. Sourcemap bridges: Jump to Lua (-- @df:node <id>) and highlightLuaLine(relPath, line).
 * Talks to C++ through vscriptCatalog / vscriptListDocs / vscriptInitDoc / vscriptLoadDoc /
 * vscriptSaveCompile / vscriptInspectLua (see src/vscript/df_vscript.h). A built-in catalog
 * keeps the canvas usable when the host returns total_nodes === 0.
 * Pure 7-bit ASCII.
 */
var DfVscript = (function () {
  'use strict';

  var GRID = 20;
  var ZOOM_MIN = 0.35, ZOOM_MAX = 2.0;
  var HEAD_H = 28, ROWS_PAD_T = 4, ROWS_PAD_B = 6, ROW_H = 22, LUA_H = 76;
  var NODE_W = { event: 200, flow: 190, action: 220, query: 200, pure: 180, lua: 240 };
  var STATE_W = 220, STATE_HEAD = 30, STATE_ROW = 20;
  var HISTORY_LIMIT = 200;

  var PIN_TYPES = ['exec', 'entity', 'player', 'vec3', 'number', 'boolean', 'string', 'asset', 'table', 'any'];
  var REALM_LABEL = { server: 'Server', client: 'Client', shared: 'Shared' };

  var CATEGORIES = [
    { id: 'event', name: 'Events', tone: 'gold', icon: 'zap' },
    { id: 'flow', name: 'Branch & Filter', tone: 'teal', icon: 'workflow' },
    { id: 'entity', name: 'Entity', tone: 'blue', icon: 'box' },
    { id: 'enemy', name: 'Enemy', tone: 'rust', icon: 'skull' },
    { id: 'weapon', name: 'Weapon', tone: 'rust', icon: 'crosshair' },
    { id: 'combat', name: 'Combat', tone: 'rust', icon: 'swords' },
    { id: 'player', name: 'Player', tone: 'gold', icon: 'user' },
    { id: 'net', name: 'Co-op Net', tone: 'teal', icon: 'users' },
    { id: 'hud', name: 'HUD', tone: 'violet', icon: 'film' },
    { id: 'audio', name: 'Audio', tone: 'teal', icon: 'volume-2' },
    { id: 'fx', name: 'FX', tone: 'violet', icon: 'sparkles' },
    { id: 'campaign', name: 'Campaign', tone: 'module', icon: 'map' },
    { id: 'snapmap', name: 'SnapMap Tile', tone: 'module', icon: 'puzzle' },
    { id: 'math', name: 'Math & Vector', tone: 'green', icon: 'activity' },
    { id: 'lua', name: 'Custom Lua', tone: 'blue', icon: 'terminal' }
  ];

  var LOGIC_TEMPLATES = [
    { id: 'weapon-proc', label: 'Weapon proc (overcharge)' },
    { id: 'enemy-hooks', label: 'Enemy hooks' },
    { id: 'custom-tile', label: 'Custom SnapMap logic tile' },
    { id: 'coop-event', label: 'Co-op event' },
    { id: 'hud-reactive', label: 'HUD reactive' }
  ];
  var FSM_TEMPLATES = [
    { id: 'enemy-boss', label: 'Enemy boss phases' },
    { id: 'enemy-ranged', label: 'Ranged enemy' },
    { id: 'companion', label: 'Companion follower' },
    { id: 'dynamic-music', label: 'Dynamic music' }
  ];
  var COND_TYPES = [
    { value: 'distance_lt', label: 'Distance below' },
    { value: 'distance_gt', label: 'Distance above' },
    { value: 'hp_pct_le', label: 'Health at or below %' },
    { value: 'has_los', label: 'Has line of sight' },
    { value: 'pain_taken', label: 'Took pain' },
    { value: 'timer_ms', label: 'After time (ms)' },
    { value: 'custom_lua', label: 'Custom Lua condition' }
  ];
  var STATE_PRESETS = [
    { name: 'Idle', anim: 'idle', cooldown: 0, hp: 100, act: 'enemy.play_anim anim=idle' },
    { name: 'Approach', anim: 'run_forward', cooldown: 0, hp: 100, act: 'enemy.set_target target=nearest_player' },
    { name: 'Melee Attack', anim: 'melee_slash', cooldown: 1200, hp: 100, act: 'enemy.play_anim anim=melee_slash' },
    { name: 'Ranged Volley', anim: 'range_volley', cooldown: 2400, hp: 100, act: 'weapon.spawn_projectile decl=projectile/plasma_bolt' },
    { name: 'Shield Guard', anim: 'guard_loop', cooldown: 4000, hp: 100, act: 'combat.set_pain pain=none' },
    { name: 'Summon Wolf', anim: 'summon', cooldown: 9000, hp: 100, act: 'entity.spawn decl=entities/hell_wolf' },
    { name: 'Phase 2 Enrage', anim: 'enrage_roar', cooldown: 0, hp: 50, act: 'enemy.set_phase phase=2' },
    { name: 'Custom State', anim: '', cooldown: 0, hp: 100, act: '' }
  ];

  /* ---------------------------------------------------------------------
   * Built-in fallback catalog (used when vscriptCatalogResult.total_nodes == 0)
   * Pin spec: "id:type[=default][|Label]" separated by ';'.
   * --------------------------------------------------------------------- */
  function humanize(id) {
    if (id === 'exec_in' || id === 'exec_out') return '';
    var s = String(id || '').replace(/_/g, ' ');
    return s.charAt(0).toUpperCase() + s.slice(1);
  }

  function pinList(spec) {
    if (!spec) return [];
    return String(spec).split(';').map(function (raw) {
      var s = raw.trim();
      if (!s) return null;
      var label = null, bar = s.indexOf('|');
      if (bar >= 0) { label = s.slice(bar + 1); s = s.slice(0, bar); }
      var def, eq = s.indexOf('=');
      if (eq >= 0) { def = s.slice(eq + 1); s = s.slice(0, eq); }
      var c = s.indexOf(':');
      var id = c >= 0 ? s.slice(0, c) : s;
      var type = c >= 0 ? s.slice(c + 1) : 'any';
      var p = { id: id, name: label !== null ? label : humanize(id), type: type };
      if (def !== undefined) p['default'] = def;
      return p;
    }).filter(Boolean);
  }

  function F(id, name, cat, kind, realm, ins, outs, doc, icon, tone) {
    var c = null;
    for (var i = 0; i < CATEGORIES.length; i++) if (CATEGORIES[i].id === cat) c = CATEGORIES[i];
    return {
      id: id, name: name, category: cat, domain: id.split('.')[0], kind: kind, realm: realm,
      tone: tone || (c ? c.tone : 'blue'), icon: icon || (c ? c.icon : 'circle-dot'), doc: doc || '',
      inputs: pinList(ins), outputs: pinList(outs)
    };
  }

  var X_IN = 'exec_in:exec', X_OUT = 'exec_out:exec', TF = 'true:exec|True;false:exec|False';
  var FALLBACK_NODES = [
    F('event.map_start', 'On Map Start', 'event', 'event', 'server', '', X_OUT, 'Runs once on the host when the map finishes loading.', 'play'),
    F('event.think', 'On Think', 'event', 'event', 'shared', '', X_OUT + ';dt:number|Delta time', 'Runs every game tick.', 'clock'),
    F('event.weapon_fire', 'On Weapon Fire', 'event', 'event', 'shared', 'weapon:asset=weapon/player/plasma_rifle', X_OUT + ';player:player;weapon:string', 'Fires when a player shoots the filtered weapon.', 'crosshair'),
    F('event.weapon_reload', 'On Weapon Reload', 'event', 'event', 'shared', 'weapon:asset=weapon/player/plasma_rifle', X_OUT + ';player:player', 'Fires when a reload starts.', 'repeat'),
    F('event.projectile_hit', 'On Projectile Hit', 'event', 'event', 'server', 'projectile:asset=projectile/plasma_bolt', X_OUT + ';target:entity;point:vec3;damage:number', 'Fires on the host when a projectile impacts.', 'target'),
    F('event.actor_spawn', 'On Actor Spawn', 'event', 'event', 'server', 'actor:asset=entities/sentinel_striker', X_OUT + ';actor:entity', 'Fires when a matching actor spawns.', 'skull'),
    F('event.actor_damaged', 'On Actor Damaged', 'event', 'event', 'server', '', X_OUT + ';actor:entity;attacker:entity;damage:number', 'Fires on the host after damage is applied.', 'heart-crack'),
    F('event.actor_killed', 'On Actor Killed', 'event', 'event', 'server', '', X_OUT + ';actor:entity;killer:entity', 'Fires on the host when an actor dies.', 'skull'),
    F('event.player_spawn', 'On Player Spawn', 'event', 'event', 'server', '', X_OUT + ';player:player', 'Fires when any player spawns.', 'user'),
    F('event.player_use', 'On Player Use', 'event', 'event', 'server', '', X_OUT + ';player:player;target:entity', 'Fires when a player presses use on an entity.', 'hand'),
    F('event.coop_sync', 'On Co-op Sync', 'event', 'event', 'client', 'key:string=boss_phase', X_OUT + ';key:string;value:any', 'Runs on every client when a replicated variable changes.', 'users'),
    F('event.snapmap_input', 'On SnapMap Input', 'event', 'event', 'server', 'input:string=on_activate', X_OUT + ';activator:player', 'Receives a SnapMap logic input on a custom tile.', 'puzzle'),

    F('flow.branch', 'If / Branch', 'flow', 'flow', 'shared', X_IN + ';condition:boolean=true', TF, 'Routes execution by a boolean condition.'),
    F('flow.compare', 'Compare', 'flow', 'flow', 'shared', X_IN + ';a:number=0;op:string=<;b:number=25', TF, 'Compares two numbers.', 'sliders'),
    F('flow.is_host', 'Is Host Authority', 'flow', 'flow', 'shared', X_IN, TF, 'True only on the host (server authority).', 'shield'),
    F('flow.cooldown', 'Cooldown', 'flow', 'flow', 'shared', X_IN + ';seconds:number=1', 'exec_out:exec|Ready;blocked:exec|Blocked', 'Passes at most once per interval.', 'clock'),
    F('flow.chance', 'Chance', 'flow', 'flow', 'shared', X_IN + ';percent:number=25', TF, 'Random roll out of 100.', 'circle-dot'),
    F('flow.is_alive', 'Is Alive', 'flow', 'flow', 'shared', X_IN + ';target:entity', TF, 'True while the entity has health.', 'heart-crack'),
    F('flow.for_each', 'For Each Player', 'flow', 'flow', 'shared', X_IN, 'loop:exec|Loop;player:player;done:exec|Done', 'Runs Loop once per connected player.', 'users'),
    F('flow.sequence', 'Sequence', 'flow', 'flow', 'shared', X_IN, 'then_0:exec|Then 0;then_1:exec|Then 1;then_2:exec|Then 2', 'Runs outputs in order.', 'list'),

    F('entity.get_position', 'Get Position', 'entity', 'query', 'shared', 'target:entity', 'position:vec3', 'World position of an entity.', 'move'),
    F('entity.set_position', 'Set Position', 'entity', 'action', 'server', X_IN + ';target:entity;position:vec3=0, 0, 0', X_OUT, 'Moves an entity on the host.', 'move'),
    F('entity.spawn', 'Spawn Entity', 'entity', 'action', 'server', X_IN + ';decl:asset=entities/sentinel_striker;position:vec3=0, 0, 0', X_OUT + ';spawned:entity', 'Spawns an entity declaration.', 'package'),
    F('entity.remove', 'Remove Entity', 'entity', 'action', 'server', X_IN + ';target:entity', X_OUT, 'Removes an entity from the world.', 'trash-2'),
    F('entity.distance', 'Distance Between', 'entity', 'query', 'shared', 'a:entity;b:entity', 'distance:number', 'Distance in game units.', 'move'),

    F('enemy.set_target', 'Set Enemy Target', 'enemy', 'action', 'server', X_IN + ';enemy:entity;target:entity', X_OUT, 'Points an AI at a new target.', 'target'),
    F('enemy.play_anim', 'Play Animation', 'enemy', 'action', 'server', X_IN + ';enemy:entity;anim:string=melee_slash', X_OUT, 'Plays an animation on an AI actor.', 'circle-play', 'green'),
    F('enemy.stagger', 'Stagger', 'enemy', 'action', 'server', X_IN + ';enemy:entity;seconds:number=0.8', X_OUT, 'Forces a stagger window.'),
    F('enemy.set_phase', 'Set Boss Phase', 'enemy', 'action', 'server', X_IN + ';enemy:entity;phase:number=2', X_OUT, 'Moves a boss to another phase.', 'flame'),

    F('weapon.add_ammo', 'Add Ammo', 'weapon', 'action', 'server', X_IN + ';player:player;amount:number=10', X_OUT, 'Grants ammo through the host (cheat-safe).', 'battery-full', 'gold'),
    F('weapon.set_fire_rate', 'Set Fire Rate', 'weapon', 'action', 'shared', X_IN + ';player:player;scale:number=1.25', X_OUT, 'Scales the active weapon fire rate.'),
    F('weapon.spawn_projectile', 'Spawn Projectile', 'weapon', 'action', 'server', X_IN + ';player:player;decl:asset=projectile/plasma_bolt;speed:number=1200', X_OUT + ';projectile:entity', 'Launches a projectile from the player muzzle.', 'target'),

    F('combat.apply_damage', 'Apply Damage', 'combat', 'action', 'server', X_IN + ';target:entity;amount:number=25;attacker:entity', X_OUT, 'Deals damage on the host.'),
    F('combat.radius_damage', 'Radius Damage', 'combat', 'action', 'server', X_IN + ';origin:vec3=0, 0, 0;radius:number=192;amount:number=40', X_OUT, 'Explosive splash damage.', 'bomb'),
    F('combat.set_pain', 'Set Pain Reaction', 'combat', 'action', 'server', X_IN + ';target:entity;pain:string=heavy', X_OUT, 'Overrides the next pain reaction.', 'heart-crack'),

    F('player.get_health', 'Get Health', 'player', 'query', 'shared', 'player:player', 'health:number', 'Current player health.', 'heart-crack'),
    F('player.give_armor', 'Give Armor', 'player', 'action', 'server', X_IN + ';player:player;amount:number=25', X_OUT, 'Adds armor on the host.', 'shield'),
    F('player.teleport', 'Teleport Player', 'player', 'action', 'server', X_IN + ';player:player;position:vec3=0, 0, 0', X_OUT, 'Moves a player on the host.', 'navigation'),
    F('player.get_local', 'Local Player', 'player', 'query', 'client', '', 'player:player', 'The player on this client.'),

    F('net.get_var', 'Get Replicated Var', 'net', 'query', 'shared', 'key:string=boss_phase', 'value:any', 'Reads a co-op replicated variable.'),
    F('net.set_var', 'Set Replicated Var', 'net', 'action', 'server', X_IN + ';key:string=boss_phase;value:any', X_OUT, 'Writes a replicated variable (host only).'),
    F('net.send_to_host', 'Send to Host', 'net', 'action', 'client', X_IN + ';message:string=request;payload:any', X_OUT, 'Sends a message from a client to the host.', 'upload'),
    F('net.broadcast', 'Broadcast to Clients', 'net', 'action', 'server', X_IN + ';message:string=event;payload:any', X_OUT, 'Sends a message from the host to every client.', 'megaphone'),

    F('hud.show_message', 'Show HUD Message', 'hud', 'action', 'client', X_IN + ';player:player;text:string=Overcharged!;seconds:number=2', X_OUT, 'Shows a short HUD message.'),
    F('hud.set_meter', 'Set HUD Meter', 'hud', 'action', 'client', X_IN + ';meter:string=charge;value:number=1', X_OUT, 'Drives a custom HUD meter.', 'sliders'),
    F('hud.flash_screen', 'Flash Screen', 'hud', 'action', 'client', X_IN + ';color:string=1, 0.4, 0.1;seconds:number=0.3', X_OUT, 'Tints the screen briefly.', 'sun'),

    F('audio.play_sound', 'Play Sound', 'audio', 'action', 'shared', X_IN + ';sound:asset=sound/weapon/plasma_charge;position:vec3', X_OUT, 'Plays a sound event.'),
    F('audio.set_music_state', 'Set Music State', 'audio', 'action', 'client', X_IN + ';state:string=combat', X_OUT, 'Switches the dynamic music state.'),

    F('fx.spawn_at', 'Spawn FX', 'fx', 'action', 'shared', X_IN + ';fx:asset=fx/plasma_burst;position:vec3', X_OUT, 'Spawns a particle effect.'),
    F('fx.set_emissive', 'Set Emissive Scale', 'fx', 'action', 'client', X_IN + ';target:entity;scale:number=2', X_OUT, 'Drives a material emissive render parm.', 'sun'),

    F('campaign.set_objective', 'Set Objective', 'campaign', 'action', 'server', X_IN + ';text:string=Destroy the gore nest', X_OUT, 'Updates the campaign objective text.'),
    F('campaign.unlock_door', 'Unlock Door', 'campaign', 'action', 'server', X_IN + ';door:string=door_north', X_OUT, 'Unlocks a campaign door.', 'key', 'gold'),

    F('snapmap.fire_output', 'Fire SnapMap Output', 'snapmap', 'action', 'server', X_IN + ';output:string=on_triggered', X_OUT, 'Fires a logic output on the custom tile.'),
    F('snapmap.get_var', 'Get SnapMap Variable', 'snapmap', 'query', 'server', 'name:string=score', 'value:number', 'Reads a SnapMap integer variable.'),

    F('math.add', 'Add', 'math', 'pure', 'shared', 'a:number=0;b:number=0', 'result:number', 'a + b'),
    F('math.multiply', 'Multiply', 'math', 'pure', 'shared', 'a:number=1;b:number=1', 'result:number', 'a * b'),
    F('math.random', 'Random Range', 'math', 'pure', 'shared', 'min:number=0;max:number=1', 'value:number', 'Uniform random number.'),
    F('vec3.make', 'Make Vector', 'math', 'pure', 'shared', 'x:number=0;y:number=0;z:number=0', 'vec:vec3|Vector', 'Builds a vec3.', 'move'),
    F('vec3.add', 'Add Vectors', 'math', 'pure', 'shared', 'a:vec3=0, 0, 0;b:vec3=0, 0, 0', 'result:vec3', 'a + b', 'move'),

    F('lua.inline', 'Custom Lua', 'lua', 'lua', 'shared', X_IN + ';value:any', X_OUT + ';result:any', 'Escape hatch: inline Lua statement. Use `value` and assign `result`.')
  ];

  function fallbackCatalog() {
    return { ok: true, total_nodes: FALLBACK_NODES.length, categories: CATEGORIES.slice(), nodes: FALLBACK_NODES.slice(), fallback: true };
  }

  /* ---------------------------------------------------------------------
   * Pure helpers
   * --------------------------------------------------------------------- */
  function snap(v) { return Math.round(v / GRID) * GRID; }
  function clamp(v, lo, hi) { return v < lo ? lo : (v > hi ? hi : v); }
  function clone(o) { return JSON.parse(JSON.stringify(o)); }
  function slugify(s) {
    var t = String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
    return t || 'untitled';
  }
  function baseName(rel) {
    var s = String(rel || '');
    s = s.slice(s.lastIndexOf('/') + 1);
    return s.replace(/\.(graph|state|timeline)\.json$/i, '').replace(/\.json$/i, '').replace(/\.lua$/i, '');
  }
  function parseMaybeJson(v) {
    if (v && typeof v === 'object') return v;
    if (typeof v === 'string' && v.trim()) {
      try { return JSON.parse(v); } catch (e) { return null; }
    }
    return null;
  }
  function typeCompatible(src, dst) {
    if (src === 'exec' || dst === 'exec') return src === dst;
    if (src === dst || src === 'any' || dst === 'any') return true;
    if (src === 'player' && dst === 'entity') return true;
    if ((src === 'asset' && dst === 'string') || (src === 'string' && dst === 'asset')) return true;
    if (src === 'number' && dst === 'string') return true;
    return false;
  }
  function wirePath(x1, y1, x2, y2) {
    var dx = x2 - x1;
    var c = Math.max(40, Math.abs(dx) * 0.5);
    if (dx < 0) c = Math.max(90, Math.abs(dx) * 0.4);
    function n(v) { return Math.round(v * 10) / 10; }
    return 'M' + n(x1) + ' ' + n(y1) + ' C' + n(x1 + c) + ' ' + n(y1) + ' ' + n(x2 - c) + ' ' + n(y2) + ' ' + n(x2) + ' ' + n(y2);
  }
  function bezierMid(x1, y1, x2, y2) {
    var dx = x2 - x1;
    var c = Math.max(40, Math.abs(dx) * 0.5);
    if (dx < 0) c = Math.max(90, Math.abs(dx) * 0.4);
    return { x: (x1 + 3 * (x1 + c) + 3 * (x2 - c) + x2) / 8, y: (y1 + 3 * y1 + 3 * y2 + y2) / 8 };
  }
  function condLabel(c) {
    if (!c || typeof c !== 'object') return 'Always';
    var v = c.value;
    switch (c.type) {
      case 'distance_lt': return 'Dist < ' + v + 'u';
      case 'distance_gt': return 'Dist > ' + v + 'u';
      case 'hp_pct_le': return 'HP <= ' + v + '%';
      case 'has_los': return 'Has LOS';
      case 'pain_taken': return 'Pain';
      case 'timer_ms': return 'After ' + v + ' ms';
      case 'custom_lua': { var s = String(v || ''); return 'Lua: ' + (s.length > 18 ? s.slice(0, 17) + '..' : s); }
      default: return String(c.type || 'Always');
    }
  }
  function stateVisual(st) {
    var s = (String(st.id || '') + ' ' + String(st.name || '')).toLowerCase();
    if (/enrage|rage|phase/.test(s)) return { icon: 'flame', tone: 'gold' };
    if (/summon|spawn/.test(s)) return { icon: 'sparkles', tone: 'violet' };
    if (/shield|guard|block/.test(s)) return { icon: 'shield', tone: 'teal' };
    if (/range|volley|shoot|projectile|fire/.test(s)) return { icon: 'target', tone: 'rust' };
    if (/melee|attack|slash|strike/.test(s)) return { icon: 'swords', tone: 'rust' };
    if (/approach|chase|move|follow|run/.test(s)) return { icon: 'navigation', tone: 'blue' };
    if (/flee|retreat/.test(s)) return { icon: 'move', tone: 'blue' };
    if (/death|dead|die/.test(s)) return { icon: 'skull', tone: 'rust' };
    if (/music|combat|calm|explore/.test(s)) return { icon: 'volume-2', tone: 'teal' };
    if (/idle|wait/.test(s)) return { icon: 'activity', tone: 'teal' };
    return { icon: 'brain', tone: 'blue' };
  }
  function parseActions(text) {
    var out = [];
    String(text || '').split('\n').forEach(function (line) {
      var s = line.trim();
      if (!s) return;
      var m = /^(\S+)\s*(.*)$/.exec(s);
      var args = {};
      var rest = m[2] || '';
      var re = /([A-Za-z_][A-Za-z0-9_]*)=("([^"]*)"|\S+)/g, mm;
      while ((mm = re.exec(rest))) {
        var raw = mm[3] !== undefined ? mm[3] : mm[2];
        var num = Number(raw);
        args[mm[1]] = (mm[3] === undefined && raw !== '' && isFinite(num)) ? num : raw;
      }
      out.push({ call: m[1], args: args });
    });
    return out;
  }
  function formatActions(list) {
    return (list || []).map(function (a) {
      if (typeof a === 'string') return a;
      var parts = [a.call || a.action || ''];
      var args = a.args || {};
      Object.keys(args).forEach(function (k) {
        var v = String(args[k]);
        parts.push(k + '=' + (/\s/.test(v) ? '"' + v + '"' : v));
      });
      return parts.join(' ');
    }).join('\n');
  }
  function toneIconAb(iconName, tone, hostToneIcon) {
    var t = tone || 'muted';
    var ab = (t !== 'muted') ? (' ab-' + t) : '';
    return hostToneIcon(iconName, t, ab.trim());
  }
  function actionCall(a) { return typeof a === 'string' ? a.split(/\s+/)[0] : String((a && (a.call || a.action || a.op)) || ''); }

  /* Sourcemap accessors tolerant of several shapes. */
  function smNodeRange(sm, id) {
    if (!sm || !id) return null;
    var tables = [sm.nodes, sm.node_lines, sm.nodeLines, sm.node_ranges];
    for (var i = 0; i < tables.length; i++) {
      var t = tables[i];
      if (!t) continue;
      if (Array.isArray(t)) {
        for (var j = 0; j < t.length; j++) {
          var e = t[j];
          if (e && (e.node === id || e.id === id || e.node_id === id)) return rangeOf(e);
        }
      } else if (t[id]) {
        return rangeOf(t[id]);
      }
    }
    return null;
    function rangeOf(e) {
      if (Array.isArray(e)) return { start: e[0] | 0, end: (e[1] || e[0]) | 0 };
      var s = e.start_line || e.start || e.line || e.startLine || 0;
      var en = e.end_line || e.end || e.endLine || s;
      return s ? { start: s | 0, end: en | 0 } : null;
    }
  }
  function smLineNode(sm, line) {
    if (!sm || !line) return null;
    var lt = sm.lines || sm.line_to_node || sm.lineToNode;
    if (lt) {
      if (Array.isArray(lt)) { if (lt[line]) return String(lt[line]); }
      else if (lt[String(line)]) return String(lt[String(line)]);
    }
    var best = null, bestSpan = 1e9;
    var tables = [sm.nodes, sm.node_lines, sm.nodeLines];
    for (var i = 0; i < tables.length; i++) {
      var t = tables[i];
      if (!t || Array.isArray(t)) continue;
      Object.keys(t).forEach(function (id) {
        var r = smNodeRange(sm, id);
        if (r && line >= r.start && line <= r.end && (r.end - r.start) < bestSpan) { best = id; bestSpan = r.end - r.start; }
      });
    }
    return best;
  }

  /* ---------------------------------------------------------------------
   * Local starter templates (used only when the host cannot scaffold)
   * --------------------------------------------------------------------- */
  function localLogicTemplate(templateId, name) {
    var slug = slugify(name);
    var doc = { format: 'doomforge.logic/1', name: slug, template: templateId, output: 'scripts/' + slug + '.lua',
      auto_host_guard: true, custom_snapmap_tile: { enabled: false, slug: '', label: '' }, nodes: [], wires: [] };
    var nid = 0, wid = 0;
    function N(type, params) { nid++; var n = { id: 'n' + nid, type: type, params: params || {} }; doc.nodes.push(n); return n.id; }
    function W(a, ap, b, bp) { wid++; doc.wires.push({ id: 'w' + wid, from: { node: a, pin: ap }, to: { node: b, pin: bp } }); }
    if (templateId === 'enemy-hooks') {
      var e1 = N('event.actor_damaged'), h = N('flow.is_host'), p = N('combat.set_pain', { pain: 'heavy' });
      W(e1, 'exec_out', h, 'exec_in'); W(h, 'true', p, 'exec_in'); W(e1, 'actor', p, 'target');
      var e2 = N('event.actor_killed'), pos = N('entity.get_position'), fx = N('fx.spawn_at', { fx: 'fx/gore_burst' });
      W(e2, 'exec_out', fx, 'exec_in'); W(e2, 'actor', pos, 'target'); W(pos, 'position', fx, 'position');
    } else if (templateId === 'custom-tile') {
      doc.custom_snapmap_tile = { enabled: true, slug: slug + '_tile', label: 'Custom Tile' };
      var i1 = N('event.snapmap_input', { input: 'on_activate' }), cd = N('flow.cooldown', { seconds: 2 });
      var o1 = N('snapmap.fire_output', { output: 'on_triggered' }), s1 = N('audio.play_sound', { sound: 'sound/ui/switch_on' });
      W(i1, 'exec_out', cd, 'exec_in'); W(cd, 'exec_out', o1, 'exec_in'); W(o1, 'exec_out', s1, 'exec_in');
    } else if (templateId === 'coop-event') {
      var u = N('event.player_use'), hh = N('flow.is_host'), sv = N('net.set_var', { key: 'switch_on', value: 'true' });
      W(u, 'exec_out', hh, 'exec_in'); W(hh, 'true', sv, 'exec_in');
      var cs = N('event.coop_sync', { key: 'switch_on' }), msg = N('hud.show_message', { text: 'Power restored', seconds: 2 });
      W(cs, 'exec_out', msg, 'exec_in');
    } else if (templateId === 'hud-reactive') {
      var th = N('event.think'), lp = N('player.get_local'), gh = N('player.get_health');
      var cmp = N('flow.compare', { op: '<', b: 25 }), fl = N('hud.flash_screen', { color: '1, 0.1, 0.1', seconds: 0.25 });
      W(th, 'exec_out', cmp, 'exec_in'); W(lp, 'player', gh, 'player'); W(gh, 'health', cmp, 'a'); W(cmp, 'true', fl, 'exec_in');
    } else {
      var f = N('event.weapon_fire', { weapon: 'weapon/player/plasma_rifle' }), c = N('flow.cooldown', { seconds: 0.5 });
      var ch = N('flow.chance', { percent: 25 }), sp = N('weapon.spawn_projectile', { decl: 'projectile/plasma_overcharge', speed: 1600 });
      var snd = N('audio.play_sound', { sound: 'sound/weapon/plasma_overcharge' });
      var hud = N('hud.show_message', { text: 'Overcharged!', seconds: 1.5 });
      var lua = N('lua.inline', { code: '-- bonus damage for the overcharge shot\nresult = (value or 0) * 1.5' });
      W(f, 'exec_out', c, 'exec_in'); W(c, 'exec_out', ch, 'exec_in'); W(ch, 'true', sp, 'exec_in');
      W(sp, 'exec_out', snd, 'exec_in'); W(snd, 'exec_out', hud, 'exec_in'); W(hud, 'exec_out', lua, 'exec_in');
      W(f, 'player', sp, 'player'); W(f, 'player', hud, 'player');
    }
    return doc;
  }

  function localFsmTemplate(templateId, name) {
    var slug = slugify(name);
    var doc = { format: 'doomforge.fsm/1', name: slug, template: templateId, output: 'scripts/' + slug + '_fsm.lua',
      target_decl: '', initial: 'idle', states: [], transitions: [] };
    var tid = 0;
    function S(id, nm, anim, cd, hp, entry, tick) {
      doc.states.push({ id: id, name: nm, anim: anim, cooldown_ms: cd, phase_hp_pct: hp,
        entry_actions: parseActions(entry || ''), tick_actions: parseActions(tick || ''), exit_actions: [] });
    }
    function T(from, to, pri, type, value) { tid++; doc.transitions.push({ id: 't' + tid, from: from, to: to, priority: pri, condition: { type: type, value: value } }); }
    if (templateId === 'dynamic-music') {
      doc.initial = 'explore';
      S('explore', 'Explore', '', 0, 100, 'audio.set_music_state state=explore');
      S('combat', 'Combat', '', 0, 100, 'audio.set_music_state state=combat');
      S('boss', 'Boss Phase', '', 0, 100, 'audio.set_music_state state=boss');
      T('explore', 'combat', 1, 'custom_lua', 'net.get_var("enemies_alive") > 0');
      T('combat', 'explore', 1, 'timer_ms', 8000);
      T('combat', 'boss', 2, 'custom_lua', 'net.get_var("boss_awake") == true');
    } else if (templateId === 'companion') {
      doc.initial = 'follow';
      S('follow', 'Follow', 'run_forward', 0, 100, 'enemy.set_target target=owner');
      S('attack', 'Melee Attack', 'melee_slash', 1500, 100, 'enemy.play_anim anim=melee_slash');
      S('retreat', 'Retreat', 'run_back', 0, 30, 'enemy.set_target target=owner');
      T('follow', 'attack', 1, 'distance_lt', 220);
      T('attack', 'follow', 1, 'distance_gt', 400);
      T('attack', 'retreat', 2, 'hp_pct_le', 30);
      T('retreat', 'follow', 1, 'timer_ms', 4000);
    } else if (templateId === 'enemy-ranged') {
      S('idle', 'Idle', 'idle', 0, 100, 'enemy.play_anim anim=idle');
      S('approach', 'Approach', 'run_forward', 0, 100, 'enemy.set_target target=nearest_player');
      S('volley', 'Ranged Volley', 'range_volley', 2400, 100, 'weapon.spawn_projectile decl=projectile/imp_fireball');
      S('flee', 'Retreat', 'run_back', 0, 100, '');
      T('idle', 'approach', 1, 'has_los', true);
      T('approach', 'volley', 1, 'distance_lt', 900);
      T('volley', 'flee', 1, 'distance_lt', 200);
      T('flee', 'approach', 1, 'timer_ms', 2000);
    } else {
      S('idle', 'Idle', 'idle', 0, 100, 'enemy.play_anim anim=idle');
      S('approach', 'Approach', 'run_forward', 0, 100, 'enemy.set_target target=nearest_player');
      S('melee', 'Melee Attack', 'melee_slash', 1200, 100, 'enemy.play_anim anim=melee_slash\ncombat.apply_damage amount=35');
      S('volley', 'Ranged Volley', 'range_volley', 2400, 100, 'weapon.spawn_projectile decl=projectile/plasma_bolt speed=1400');
      S('shield', 'Shield Guard', 'guard_loop', 4000, 100, 'combat.set_pain pain=none');
      S('summon', 'Summon Wolf', 'summon', 9000, 100, 'entity.spawn decl=entities/hell_wolf');
      S('enrage', 'Phase 2 Enrage', 'enrage_roar', 0, 50, 'enemy.set_phase phase=2\nfx.set_emissive scale=3');
      T('idle', 'approach', 1, 'has_los', true);
      T('approach', 'melee', 1, 'distance_lt', 280);
      T('approach', 'volley', 2, 'distance_gt', 600);
      T('melee', 'approach', 1, 'timer_ms', 1200);
      T('volley', 'approach', 1, 'timer_ms', 2400);
      T('approach', 'shield', 3, 'pain_taken', true);
      T('shield', 'approach', 1, 'timer_ms', 3000);
      T('approach', 'summon', 4, 'timer_ms', 9000);
      T('summon', 'approach', 1, 'timer_ms', 1500);
      T('approach', 'enrage', 0, 'hp_pct_le', 50);
      T('enrage', 'approach', 1, 'timer_ms', 2000);
    }
    return doc;
  }

  /* ---------------------------------------------------------------------
   * Controller
   * --------------------------------------------------------------------- */
  function create(host) {
    var esc = host.escapeHtml;
    var icon = host.iconSvg;
    var toneIcon = function (ic, tn) { return toneIconAb(ic, tn, host.toneIcon); };
    var els = {};
    var S = {
      mode: 'logic',
      catalog: null, catIndex: {}, catList: [], catalogFallback: true, catalogRequested: false,
      docs: { logic: [], fsm: [] }, docsRequested: false,
      cur: { logic: null, fsm: null },
      views: {},
      sel: { nodes: [], wires: [] },
      overview: null, overviewRequest: '', overviewTimer: 0,
      lineMaps: {},
      openLua: '',
      pendingInit: null,
      dapNode: '',
      active: false,
      needsFit: false,
      spaceDown: false,
      hintTimer: 0,
      addPop: { open: false, items: [], sel: 0, worldX: 0, worldY: 0, pending: null },
      newPop: { open: false }
    };
    var drag = null;

    function $(id) { return host.byId(id); }

    /* ---------------- catalog ---------------- */
    function catTone(catId) {
      for (var i = 0; i < CATEGORIES.length; i++) if (CATEGORIES[i].id === catId) return CATEGORIES[i];
      return null;
    }
    function normPin(p) {
      if (typeof p === 'string') return pinList(p)[0];
      var id = String(p.id || p.name || 'pin');
      var out = { id: id, name: (p.label !== undefined ? p.label : (p.name !== undefined && p.name !== p.id ? p.name : humanize(id))), type: String(p.type || 'any').toLowerCase() };
      if (out.type === 'bool') out.type = 'boolean';
      if (PIN_TYPES.indexOf(out.type) < 0) out.type = (out.type === 'int' || out.type === 'float') ? 'number' : 'any';
      if (p['default'] !== undefined) out['default'] = p['default'];
      return out;
    }
    function normNode(n) {
      var id = String(n.id || n.type || '');
      var rawKind = n.kind || (id.indexOf('event.') === 0 || id.indexOf('on.') === 0 ? 'event' : id.indexOf('flow.') === 0 ? 'flow' : id.indexOf('lua.') === 0 ? 'lua' : 'action');
      var kind = rawKind === 'kit' ? 'action' : rawKind;
      var cat = n.category || n.module || id.split('.')[0];
      var ct = catTone(cat);
      var ins = (n.inputs || n.ins || []).map(normPin).filter(Boolean);
      var outs = (n.outputs || n.outs || []).map(normPin).filter(Boolean);
      var hasExecIn = ins.some(function (p) { return p.type === 'exec'; });
      var hasExecOut = outs.some(function (p) { return p.type === 'exec'; });
      if ((kind === 'action' || kind === 'lua') && !hasExecIn) ins.unshift({ id: 'exec_in', name: '', type: 'exec' });
      if ((kind === 'action' || kind === 'lua' || kind === 'event') && !hasExecOut) outs.unshift({ id: 'exec_out', name: '', type: 'exec' });
      return {
        id: id, name: n.name || n.title || n.label || id, category: cat, domain: n.domain || cat, kind: kind,
        realm: String(n.realm || 'shared').toLowerCase(),
        client_callable: !!n.client_callable,
        tone: n.tone || (ct ? ct.tone : 'blue'),
        icon: n.icon || (ct ? ct.icon : 'circle-dot'), doc: n.doc || n.description || '', inputs: ins, outputs: outs
      };
    }
    function setCatalog(cat) {
      var c = parseMaybeJson(cat);
      var useFallback = !c || !(c.total_nodes > 0) || !Array.isArray(c.nodes) || !c.nodes.length;
      if (useFallback) c = fallbackCatalog();
      S.catalog = c;
      S.catalogFallback = !!useFallback;
      S.catIndex = {};
      S.catList = [];
      c.nodes.forEach(function (raw) {
        var n = normNode(raw);
        if (!n.id) return;
        S.catIndex[n.id] = n;
        S.catList.push(n);
      });
      if (!useFallback) {
        FALLBACK_NODES.forEach(function (raw) {
          if (!S.catIndex[raw.id] && (raw.id.indexOf('event.') === 0 || raw.id.indexOf('flow.') === 0 || raw.id === 'lua.inline')) {
            var n = normNode(raw);
            S.catIndex[n.id] = n;
            S.catList.push(n);
          }
        });
      }
      if (els.addCat) {
        var prevCat = els.addCat.value || '';
        var catRows = Array.isArray(c.categories) && c.categories.length ? c.categories : CATEGORIES.map(function (cc) { return { id: cc.id, label: cc.name }; });
        var opts = '<option value="">All categories (' + S.catList.length + ')</option>';
        catRows.forEach(function (cr) {
          var id = cr.id || cr.category || '';
          if (!id) return;
          var lbl = cr.label || cr.name || humanize(id);
          var cnt = typeof cr.count === 'number' ? (' (' + cr.count + ')') : '';
          opts += '<option value="' + esc(id) + '">' + esc(lbl + cnt) + '</option>';
        });
        els.addCat.innerHTML = opts;
        els.addCat.value = prevCat;
      }
    }
    function nodeDef(n) {
      var d = S.catIndex[n.type];
      if (d) return d;
      var ins = [{ id: 'exec_in', name: '', type: 'exec' }], outs = [{ id: 'exec_out', name: '', type: 'exec' }];
      var sess = S.cur.logic;
      if (sess) {
        sess.doc.wires.forEach(function (w) {
          if (w.to.node === n.id && !ins.some(function (p) { return p.id === w.to.pin; })) ins.push({ id: w.to.pin, name: humanize(w.to.pin), type: 'any' });
          if (w.from.node === n.id && !outs.some(function (p) { return p.id === w.from.pin; })) outs.push({ id: w.from.pin, name: humanize(w.from.pin), type: 'any' });
        });
      }
      Object.keys(n.params || {}).forEach(function (k) { if (!ins.some(function (p) { return p.id === k; })) ins.push({ id: k, name: humanize(k), type: 'any' }); });
      return { id: n.type, name: n.type, category: 'lua', kind: 'action', realm: 'shared', tone: 'muted', icon: 'circle-help', doc: 'Unknown node type (not in the catalog).', inputs: ins, outputs: outs, missing: true };
    }

    /* ---------------- doc normalization ---------------- */
    function normEnd(e, fallbackPin) {
      if (!e) return { node: '', pin: fallbackPin };
      if (typeof e === 'string') { var d = e.indexOf('.'); return d > 0 ? { node: e.slice(0, d), pin: e.slice(d + 1) } : { node: e, pin: fallbackPin }; }
      return { node: String(e.node || e.node_id || e.id || ''), pin: String(e.pin || e.port || fallbackPin) };
    }
    function normalizeLogicDoc(doc) {
      if (!doc.nodes) doc.nodes = [];
      var wires = doc.wires || doc.edges || doc.links || [];
      delete doc.edges; delete doc.links;
      var seq = 0;
      doc.wires = wires.map(function (w) {
        seq++;
        var from = w.from !== undefined ? normEnd(w.from, 'exec_out') : { node: String(w.from_node || w.src || ''), pin: String(w.from_pin || w.src_pin || 'exec_out') };
        var to = w.to !== undefined ? normEnd(w.to, 'exec_in') : { node: String(w.to_node || w.dst || ''), pin: String(w.to_pin || w.dst_pin || 'exec_in') };
        var out = {};
        for (var k in w) if (Object.prototype.hasOwnProperty.call(w, k) && ['from', 'to', 'from_node', 'from_pin', 'to_node', 'to_pin', 'src', 'dst', 'src_pin', 'dst_pin'].indexOf(k) < 0) out[k] = w[k];
        out.id = String(w.id || ('w' + seq));
        out.from = from;
        out.to = to;
        return out;
      });
      var missingPos = false;
      doc.nodes.forEach(function (n, i) {
        n.id = String(n.id || ('n' + (i + 1)));
        n.type = String(n.type || n.node || n.kind || 'lua.inline');
        if (!n.params || typeof n.params !== 'object') n.params = {};
        if (typeof n.x !== 'number' || typeof n.y !== 'number' || !isFinite(n.x) || !isFinite(n.y)) missingPos = true;
      });
      if (!doc.output) doc.output = 'scripts/' + slugify(doc.name || 'graph') + '.lua';
      if (doc.auto_host_guard === undefined) doc.auto_host_guard = true;
      if (!doc.custom_snapmap_tile || typeof doc.custom_snapmap_tile !== 'object') doc.custom_snapmap_tile = { enabled: false, slug: '', label: '' };
      if (!doc.format) doc.format = 'doomforge.logic/1';
      return missingPos;
    }
    function normalizeFsmDoc(doc) {
      if (!doc.states) doc.states = [];
      var trans = Array.isArray(doc.transitions) ? doc.transitions.slice() : [];
      var nested = false;
      doc.states.forEach(function (st, i) {
        st.id = String(st.id || ('s' + (i + 1)));
        if (!st.name) st.name = st.label || humanize(st.id);
        ['entry_actions', 'tick_actions', 'exit_actions'].forEach(function (k) { if (!Array.isArray(st[k])) st[k] = []; });
        if (Array.isArray(st.transitions)) {
          nested = true;
          st.transitions.forEach(function (t) { trans.push(Object.assign({ from: st.id }, t)); });
          delete st.transitions;
        }
      });
      var seq = 0, missingPos = false;
      doc.transitions = trans.map(function (t) {
        seq++;
        t.id = String(t.id || ('t' + seq));
        t.from = String(t.from || '');
        t.to = String(t.to || t.target || '');
        delete t.target;
        if (typeof t.priority !== 'number') t.priority = Number(t.priority) || 1;
        if (!t.condition || typeof t.condition !== 'object') {
          if (t.when && typeof t.when === 'object') {
            var wk = Object.keys(t.when)[0] || 'timer_ms';
            t.condition = { type: wk, value: t.when[wk] };
            delete t.when;
          } else {
            t.condition = (t.type || t.when) ? { type: t.type || t.when, value: t.value } : { type: 'timer_ms', value: 1000 };
            delete t.type; delete t.when; delete t.value;
          }
        }
        return t;
      });
      doc.states.forEach(function (st) { if (typeof st.x !== 'number' || typeof st.y !== 'number') missingPos = true; });
      if (!doc.initial && doc.states.length) doc.initial = doc.states[0].id;
      if (!doc.output) doc.output = 'scripts/' + slugify(doc.name || 'states') + '_fsm.lua';
      if (!doc.format) doc.format = 'doomforge.fsm/1';
      if (nested) doc._nestedTransitions = true;
      return missingPos;
    }
    function serializeDoc(kind, doc) {
      var out = clone(doc);
      if (kind === 'fsm' && out._nestedTransitions) {
        out.states.forEach(function (st) {
          st.transitions = out.transitions.filter(function (t) { return t.from === st.id; }).map(function (t) {
            var c = clone(t); delete c.from; return c;
          });
        });
      }
      delete out._nestedTransitions;
      return JSON.stringify(out, null, 2) + '\n';
    }

    /* ---------------- sessions & history ---------------- */
    function makeSession(kind, doc, relPath, sourcemap, unsaved) {
      var missing = kind === 'logic' ? normalizeLogicDoc(doc) : normalizeFsmDoc(doc);
      var sess = { kind: kind, doc: doc, relPath: relPath || '', sourcemap: parseMaybeJson(sourcemap), outPrimaryRel: '',
        dirty: !!unsaved, unsaved: !!unsaved, undo: [], redo: [], errors: {}, compiling: false };
      S.cur[kind] = sess;
      if (missing) autoLayout(kind);
      return sess;
    }
    function sess() { return S.cur[S.mode]; }
    function checkpoint() {
      var s = sess();
      if (!s) return;
      s.undo.push(JSON.stringify(s.doc));
      if (s.undo.length > HISTORY_LIMIT) s.undo.shift();
      s.redo = [];
    }
    function markDirty() {
      var s = sess();
      if (!s) return;
      s.dirty = true;
      renderDocSelect();
      renderStrip();
    }
    function undo() {
      var s = sess();
      if (!s || !s.undo.length) return false;
      s.redo.push(JSON.stringify(s.doc));
      s.doc = JSON.parse(s.undo.pop());
      s.dirty = true;
      pruneSelection();
      renderAll();
      pushInspector();
      return true;
    }
    function redo() {
      var s = sess();
      if (!s || !s.redo.length) return false;
      s.undo.push(JSON.stringify(s.doc));
      s.doc = JSON.parse(s.redo.pop());
      s.dirty = true;
      pruneSelection();
      renderAll();
      pushInspector();
      return true;
    }

    /* ---------------- geometry ---------------- */
    function nodeGeom(n) {
      var d = nodeDef(n);
      var w = NODE_W[d.kind] || 210;
      var rows = Math.max(d.inputs.length, d.outputs.length, 1);
      var h = 1 + HEAD_H + ROWS_PAD_T + rows * ROW_H + ROWS_PAD_B + (d.kind === 'lua' ? LUA_H : 0) + 1;
      return { w: w, h: h, rows: rows, def: d };
    }
    function pinPos(n, pinId, dir) {
      var g = nodeGeom(n);
      var list = dir === 'in' ? g.def.inputs : g.def.outputs;
      var idx = 0;
      for (var i = 0; i < list.length; i++) if (list[i].id === pinId) { idx = i; break; }
      return { x: n.x + (dir === 'in' ? 0 : g.w), y: n.y + 1 + HEAD_H + ROWS_PAD_T + idx * ROW_H + ROW_H / 2 };
    }
    function pinType(n, pinId, dir) {
      var d = nodeDef(n);
      var list = dir === 'in' ? d.inputs : d.outputs;
      for (var i = 0; i < list.length; i++) if (list[i].id === pinId) return list[i].type;
      return 'any';
    }
    function stateGeom(st) {
      var acts = (st.entry_actions || []).length + (st.tick_actions || []).length;
      var rows = 2 + Math.min(3, acts) + (acts > 3 ? 1 : 0);
      return { w: STATE_W, h: 1 + STATE_HEAD + 6 + rows * STATE_ROW + 6 + 1 };
    }
    function findNode(id) {
      var s = S.cur.logic;
      if (!s) return null;
      for (var i = 0; i < s.doc.nodes.length; i++) if (s.doc.nodes[i].id === id) return s.doc.nodes[i];
      return null;
    }
    function findState(id) {
      var s = S.cur.fsm;
      if (!s) return null;
      for (var i = 0; i < s.doc.states.length; i++) if (s.doc.states[i].id === id) return s.doc.states[i];
      return null;
    }
    function itemRects() {
      var s = sess();
      if (!s) return [];
      if (S.mode === 'logic') return s.doc.nodes.map(function (n) { var g = nodeGeom(n); return { id: n.id, x: n.x, y: n.y, w: g.w, h: g.h }; });
      return s.doc.states.map(function (st) { var g = stateGeom(st); return { id: st.id, x: st.x, y: st.y, w: g.w, h: g.h }; });
    }
    function boundsOf(rects) {
      var b = { x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity };
      rects.forEach(function (r) {
        b.x0 = Math.min(b.x0, r.x); b.y0 = Math.min(b.y0, r.y);
        b.x1 = Math.max(b.x1, r.x + r.w); b.y1 = Math.max(b.y1, r.y + r.h);
      });
      if (!isFinite(b.x0)) b = { x0: 0, y0: 0, x1: 400, y1: 300 };
      return b;
    }
    function viewKey() { var s = sess(); return S.mode + ':' + (s ? (s.relPath || s.doc.name || '') : ''); }
    function view() {
      var k = viewKey();
      if (!S.views[k]) S.views[k] = { zoom: 1, panX: 40, panY: 40 };
      return S.views[k];
    }
    function nextId(prefix, list) {
      var max = 0;
      list.forEach(function (o) {
        var m = new RegExp('^' + prefix + '(\\d+)$').exec(String(o.id));
        if (m) max = Math.max(max, parseInt(m[1], 10));
      });
      return prefix + (max + 1);
    }

    /* ---------------- graph semantics ---------------- */
    function execRoots(nodeId) {
      var s = S.cur.logic;
      var seen = {}, roots = [];
      var stack = [nodeId];
      while (stack.length) {
        var id = stack.pop();
        if (seen[id]) continue;
        seen[id] = true;
        var n = findNode(id);
        if (!n) continue;
        var d = nodeDef(n);
        if (d.kind === 'event') { roots.push(n); continue; }
        s.doc.wires.forEach(function (w) {
          if (w.to.node === id && pinType(n, w.to.pin, 'in') === 'exec') stack.push(w.from.node);
        });
      }
      return roots;
    }
    function execReaches(fromId, targetId) {
      var s = S.cur.logic;
      var seen = {}, stack = [fromId];
      while (stack.length) {
        var id = stack.pop();
        if (id === targetId) return true;
        if (seen[id]) continue;
        seen[id] = true;
        s.doc.wires.forEach(function (w) {
          var fn = findNode(w.from.node);
          if (w.from.node === id && fn && pinType(fn, w.from.pin, 'out') === 'exec') stack.push(w.to.node);
        });
      }
      return false;
    }
    function canConnect(a, b) {
      if (!a || !b) return { ok: false, reason: '' };
      if (a.dir === b.dir) return { ok: false, reason: 'Connect an output plug to an input socket.' };
      var out = a.dir === 'out' ? a : b, inn = a.dir === 'out' ? b : a;
      if (out.node === inn.node) return { ok: false, reason: 'A node cannot be wired to itself.' };
      var on = findNode(out.node), inNode = findNode(inn.node);
      if (!on || !inNode) return { ok: false, reason: '' };
      var ot = pinType(on, out.pin, 'out'), it = pinType(inNode, inn.pin, 'in');
      var od = nodeDef(on), idf = nodeDef(inNode);
      if ((ot === 'exec') !== (it === 'exec')) return { ok: false, reason: 'Exec flow plugs only connect to exec plugs; data sockets only connect to data.' };
      if (!typeCompatible(ot, it)) return { ok: false, reason: 'Type mismatch: a ' + ot + ' output cannot feed a ' + it + ' input.' };
      if (ot === 'exec') {
        if (execReaches(inn.node, out.node)) return { ok: false, reason: 'This wire would create an execution loop.' };
        if (idf.realm === 'server') {
          var roots = execRoots(out.node);
          if (od.kind === 'event') roots = [on];
          for (var i = 0; i < roots.length; i++) {
            var rd = nodeDef(roots[i]);
            if (rd.realm === 'client') {
              return { ok: false, reason: 'Co-op hazard: server-only "' + idf.name + '" cannot run inside client hook "' + rd.name + '". Route it through Net > Send to Host.' };
            }
          }
        }
      } else if (od.realm === 'client' && idf.realm === 'server') {
        return { ok: false, reason: 'Co-op hazard: client-side "' + od.name + '" cannot feed server-only "' + idf.name + '".' };
      }
      return { ok: true, out: out, inn: inn, type: ot };
    }
    function addWire(out, inn) {
      var s = S.cur.logic;
      var on = findNode(out.node), inNode = findNode(inn.node);
      var ot = pinType(on, out.pin, 'out');
      checkpoint();
      s.doc.wires = s.doc.wires.filter(function (w) {
        if (ot === 'exec') return !(w.from.node === out.node && w.from.pin === out.pin);
        return !(w.to.node === inn.node && w.to.pin === inn.pin);
      });
      var id = nextId('w', s.doc.wires);
      s.doc.wires.push({ id: id, from: { node: out.node, pin: out.pin }, to: { node: inn.node, pin: inn.pin } });
      if (inNode && inNode.params && Object.prototype.hasOwnProperty.call(inNode.params, inn.pin) && ot !== 'exec') {
        /* keep literal for when the wire is removed */
      }
      markDirty();
      return id;
    }
    function isPinWired(nodeId, pinId, dir) {
      var s = S.cur.logic;
      for (var i = 0; i < s.doc.wires.length; i++) {
        var w = s.doc.wires[i];
        if (dir === 'in' && w.to.node === nodeId && w.to.pin === pinId) return true;
        if (dir === 'out' && w.from.node === nodeId && w.from.pin === pinId) return true;
      }
      return false;
    }

    /* ---------------- layout ---------------- */
    function autoLayout(kind) {
      var s = S.cur[kind];
      if (!s) return;
      if (kind === 'fsm') {
        var doc = s.doc, level = {}, order = [];
        var start = doc.initial || (doc.states[0] && doc.states[0].id);
        if (start) { level[start] = 0; order.push(start); }
        for (var qi = 0; qi < order.length; qi++) {
          var cur = order[qi];
          doc.transitions.slice().sort(function (a, b) { return a.priority - b.priority; }).forEach(function (t) {
            if (t.from === cur && level[t.to] === undefined && findStateIn(doc, t.to)) { level[t.to] = level[cur] + 1; order.push(t.to); }
          });
        }
        var maxL = 0;
        Object.keys(level).forEach(function (k) { maxL = Math.max(maxL, level[k]); });
        doc.states.forEach(function (st) { if (level[st.id] === undefined) { level[st.id] = maxL + 1; order.push(st.id); } });
        /* Wrap tall FSM columns (> 3 states in one BFS rank) into sub-columns with generous horizontal breathing room */
        var rankCount = {}, colY = {};
        order.forEach(function (id) {
          var st = findStateIn(doc, id);
          var r0 = level[id];
          var idxInRank = rankCount[r0] || 0;
          rankCount[r0] = idxInRank + 1;
          var col = r0 + Math.floor(idxInRank / 3);
          st.x = 40 + col * 360;
          st.y = colY[col] === undefined ? 40 : colY[col];
          colY[col] = snap(st.y + stateGeom(st).h + 60);
        });
        return;
      }
      var d = s.doc, depth = {};
      var byId = {};
      d.nodes.forEach(function (n) { byId[n.id] = n; });
      d.nodes.forEach(function (n) { if (nodeDef(n).kind === 'event') depth[n.id] = 0; });
      for (var iter = 0; iter < d.nodes.length + 2; iter++) {
        var changed = false;
        d.wires.forEach(function (w) {
          var a = byId[w.from.node], b = byId[w.to.node];
          if (!a || !b) return;
          if (pinType(a, w.from.pin, 'out') !== 'exec') return;
          if (depth[a.id] === undefined) return;
          var nd = depth[a.id] + 1;
          if (depth[b.id] === undefined || depth[b.id] < nd) { depth[b.id] = nd; changed = true; }
        });
        if (!changed) break;
      }
      for (var it2 = 0; it2 < 4; it2++) {
        d.nodes.forEach(function (n) {
          if (depth[n.id] !== undefined) return;
          var consumers = d.wires.filter(function (w) { return w.from.node === n.id && depth[w.to.node] !== undefined; });
          if (consumers.length) {
            var m = Infinity;
            consumers.forEach(function (w) { m = Math.min(m, depth[w.to.node]); });
            depth[n.id] = Math.max(0, m - 1);
          }
        });
      }
      d.nodes.forEach(function (n) { if (depth[n.id] === undefined) depth[n.id] = 0; });
      var cols = {};
      d.nodes.forEach(function (n) { (cols[depth[n.id]] = cols[depth[n.id]] || []).push(n); });
      /* Wrap long horizontal chains (> 3 columns) into clean row bands so graphs frame at crisp readable zoom */
      var COLS_PER_BAND = 3;
      var bandBottom = {};
      var placedY = {};
      Object.keys(cols).map(Number).sort(function (a, b) { return a - b; }).forEach(function (c) {
        var band = Math.floor(c / COLS_PER_BAND);
        var colInBand = c % COLS_PER_BAND;
        var bandTop = band === 0 ? 40 : snap((bandBottom[band - 1] || 200) + 60);
        var list = cols[c];
        list.forEach(function (n, i) {
          var preds = d.wires.filter(function (w) { return w.to.node === n.id && placedY[w.from.node] !== undefined; });
          var sum = 0;
          preds.forEach(function (w) { sum += placedY[w.from.node]; });
          n._key = preds.length ? sum / preds.length : 1e6 + i;
        });
        list.sort(function (a, b) { return a._key - b._key; });
        var y = bandTop;
        list.forEach(function (n) {
          delete n._key;
          n.x = 40 + colInBand * 260;
          n.y = snap(y);
          placedY[n.id] = n.y;
          y = n.y + nodeGeom(n).h + 40;
          bandBottom[band] = Math.max(bandBottom[band] || 0, n.y + nodeGeom(n).h);
        });
      });
    }
    function findStateIn(doc, id) {
      for (var i = 0; i < doc.states.length; i++) if (doc.states[i].id === id) return doc.states[i];
      return null;
    }
    function fitView() {
      var c = els.canvas;
      if (!c) return;
      var w = c.clientWidth, h = c.clientHeight;
      if (!w || !h) { S.needsFit = true; return; }
      S.needsFit = false;
      var b = boundsOf(itemRects());
      var bw = Math.max(1, b.x1 - b.x0), bh = Math.max(1, b.y1 - b.y0);
      var z = clamp(Math.min((w - 60) / bw, (h - 60) / bh, 1), ZOOM_MIN, ZOOM_MAX);
      var v = view();
      v.zoom = z;
      v.panX = (w - bw * z) / 2 - b.x0 * z;
      v.panY = (h - bh * z) / 2 - b.y0 * z;
      applyView();
    }
    function zoomAt(factor, cx, cy) {
      var v = view();
      var z = clamp(v.zoom * factor, ZOOM_MIN, ZOOM_MAX);
      var wx = (cx - v.panX) / v.zoom, wy = (cy - v.panY) / v.zoom;
      v.zoom = z;
      v.panX = cx - wx * z;
      v.panY = cy - wy * z;
      applyView();
    }
    function applyView() {
      if (!els.world || !els.canvas) return;
      var v = view();
      els.world.style.transform = 'translate(' + v.panX + 'px,' + v.panY + 'px) scale(' + v.zoom + ')';
      var step = GRID;
      while (step * v.zoom < 9) step *= 5;
      var minor = step * v.zoom, major = minor * 5;
      els.canvas.style.backgroundSize = major + 'px ' + major + 'px, ' + major + 'px ' + major + 'px, ' + minor + 'px ' + minor + 'px';
      var pos = v.panX + 'px ' + v.panY + 'px';
      els.canvas.style.backgroundPosition = pos + ', ' + pos + ', ' + pos;
      if (els.zoomText) els.zoomText.textContent = Math.round(v.zoom * 100) + '%';
    }
    function toWorld(clientX, clientY) {
      var r = els.canvas.getBoundingClientRect();
      var v = view();
      return { x: (clientX - r.left - v.panX) / v.zoom, y: (clientY - r.top - v.panY) / v.zoom, cx: clientX - r.left, cy: clientY - r.top };
    }
    function centerOn(id) {
      var rects = itemRects();
      var r = null;
      rects.forEach(function (x) { if (x.id === id) r = x; });
      if (!r || !els.canvas.clientWidth) return;
      var v = view();
      var cx = els.canvas.clientWidth / 2, cy = els.canvas.clientHeight / 2;
      var wx = r.x + r.w / 2, wy = r.y + r.h / 2;
      var sx = wx * v.zoom + v.panX, sy = wy * v.zoom + v.panY;
      if (sx < 30 || sy < 30 || sx > els.canvas.clientWidth - 30 || sy > els.canvas.clientHeight - 30) {
        v.panX = cx - wx * v.zoom;
        v.panY = cy - wy * v.zoom;
        applyView();
      }
    }

    /* ---------------- rendering: logic ---------------- */
    function litField(n, p, narrow) {
      var v = n.params[p.id] !== undefined ? n.params[p.id] : (p['default'] !== undefined ? p['default'] : '');
      if (p.type === 'boolean') {
        var on = (v === true || v === 'true' || v === 1 || v === '1' || v === 'yes');
        return '<input type="checkbox" class="vs-lit-check" data-lit="' + esc(p.id) + '"' + (on ? ' checked' : '') + ' aria-label="' + esc(p.name || p.id) + '">';
      }
      if (['number', 'string', 'asset', 'vec3', 'any'].indexOf(p.type) < 0) return '';
      if (p.type === 'any' && v === '') return '';
      return '<input type="text" class="vs-lit' + (narrow ? ' narrow' : '') + (p.type === 'number' ? ' num' : '') + '" data-lit="' + esc(p.id) + '" value="' + esc(String(v)) + '" spellcheck="false" aria-label="' + esc(p.name || p.id) + '" title="' + esc((p.name || p.id) + ' (' + p.type + ')') + '">';
    }
    function portHtml(n, p, dir) {
      var wired = isPinWired(n.id, p.id, dir);
      return '<span class="vs-port vs-port-' + dir + ' vs-t-' + esc(p.type) + (wired ? ' wired' : '') + '" data-pin="' + esc(p.id) + '" data-dir="' + dir +
        '" data-type="' + esc(p.type) + '" title="' + esc((p.name || (p.type === 'exec' ? 'Exec' : p.id)) + ' : ' + p.type) + '"></span>';
    }
    function nodeHtml(n) {
      var g = nodeGeom(n), d = g.def;
      var s = S.cur.logic;
      var selected = S.sel.nodes.indexOf(n.id) >= 0;
      var err = s.errors[n.id];
      var cls = 'vs-node vs-k-' + d.kind + (selected ? ' selected' : '') + (err ? ' has-error' : '') + (S.dapNode === n.id ? ' dap-hit' : '') + (d.missing ? ' missing' : '');
      var h = '<div class="' + cls + '" data-node="' + esc(n.id) + '" style="left:' + n.x + 'px;top:' + n.y + 'px;width:' + g.w + 'px">';
      h += '<div class="vs-node-head">';
      if (d.kind === 'flow') h += '<span class="vs-diamond" aria-hidden="true"></span>';
      h += toneIcon(d.icon, d.tone) + '<span class="vs-node-title" title="' + esc(d.doc || d.name) + '">' + esc(n.label || d.name) + '</span>';
      h += '<span class="vs-realm vs-realm-' + esc(d.realm) + '" title="Runs on ' + esc(REALM_LABEL[d.realm] || d.realm) + '">' + esc(REALM_LABEL[d.realm] || d.realm) + '</span>';
      h += '</div><div class="vs-node-rows">';
      for (var r = 0; r < g.rows; r++) {
        var pi = d.inputs[r], po = d.outputs[r];
        h += '<div class="vs-row">';
        if (pi) {
          var wiredIn = isPinWired(n.id, pi.id, 'in');
          h += '<span class="vs-pin vs-pin-in">' + portHtml(n, pi, 'in') + '<span class="vs-pin-name">' + esc(pi.name) + '</span>' +
            (!wiredIn && pi.type !== 'exec' ? litField(n, pi, !!po && po.name) : '') + '</span>';
        } else {
          h += '<span class="vs-pin vs-pin-in"></span>';
        }
        if (po) h += '<span class="vs-pin vs-pin-out"><span class="vs-pin-name">' + esc(po.name) + '</span>' + portHtml(n, po, 'out') + '</span>';
        h += '</div>';
      }
      h += '</div>';
      if (d.kind === 'lua') {
        h += '<textarea class="vs-lua-code" data-lua-code="1" spellcheck="false" aria-label="Custom Lua snippet">' + esc(String(n.params.code || '')) + '</textarea>';
      }
      if (err) h += '<span class="vs-node-err" title="' + esc(err) + '">' + icon('triangle-alert') + '</span>';
      h += '</div>';
      return h;
    }
    function svgBox(rects) {
      var b = boundsOf(rects), pad = 3000;
      return { x: Math.floor(b.x0 - pad), y: Math.floor(b.y0 - pad), w: Math.ceil(b.x1 - b.x0 + 2 * pad), h: Math.ceil(b.y1 - b.y0 + 2 * pad) };
    }
    function svgOpen(rects) {
      var box = svgBox(rects);
      return '<svg class="vs-wires" aria-hidden="true" style="left:' + box.x + 'px;top:' + box.y + 'px;width:' + box.w + 'px;height:' + box.h +
        'px" viewBox="' + box.x + ' ' + box.y + ' ' + box.w + ' ' + box.h + '">' +
        '<defs><marker id="vsArrow" class="vs-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z"></path></marker>' +
        '<marker id="vsArrowSel" class="vs-arrow sel" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z"></path></marker></defs>';
    }
    function logicWiresSvg() {
      var s = S.cur.logic, h = '';
      s.doc.wires.forEach(function (w) {
        var a = findNode(w.from.node), b = findNode(w.to.node);
        if (!a || !b) return;
        var p1 = pinPos(a, w.from.pin, 'out'), p2 = pinPos(b, w.to.pin, 'in');
        var t = pinType(a, w.from.pin, 'out');
        var d = wirePath(p1.x, p1.y, p2.x, p2.y);
        var sel = S.sel.wires.indexOf(w.id) >= 0;
        h += '<g class="vs-wire-g' + (sel ? ' selected' : '') + '" data-wire="' + esc(w.id) + '"><path class="vs-wire-hit" d="' + d + '"></path>' +
          '<path class="vs-wire vs-t-' + esc(t) + (t === 'exec' ? ' vs-wire-exec' : '') + '" d="' + d + '"></path></g>';
      });
      return h;
    }
    function renderLogic() {
      var s = S.cur.logic;
      var rects = itemRects();
      var h = svgOpen(rects) + logicWiresSvg() + '<path class="vs-wire vs-wire-temp" id="vsTempWire" d=""></path></svg>';
      s.doc.nodes.forEach(function (n) { h += nodeHtml(n); });
      els.world.innerHTML = h;
    }
    function renderWiresOnly() {
      var svg = els.world && els.world.querySelector('svg.vs-wires');
      if (!svg) return;
      var rects = itemRects();
      var box = svgBox(rects);
      svg.style.left = box.x + 'px'; svg.style.top = box.y + 'px'; svg.style.width = box.w + 'px'; svg.style.height = box.h + 'px';
      svg.setAttribute('viewBox', box.x + ' ' + box.y + ' ' + box.w + ' ' + box.h);
      var defs = svg.querySelector('defs');
      var defsHtml = defs ? defs.outerHTML : '';
      var body = S.mode === 'logic' ? logicWiresSvg() : fsmTransSvg();
      svg.innerHTML = defsHtml + body + '<path class="vs-wire vs-wire-temp" id="vsTempWire" d=""></path>';
      if (S.mode === 'fsm') positionTransLabels();
    }

    /* ---------------- rendering: fsm ---------------- */
    function stateHtml(st) {
      var s = S.cur.fsm;
      var g = stateGeom(st), vis = stateVisual(st);
      var selected = S.sel.nodes.indexOf(st.id) >= 0;
      var initial = s.doc.initial === st.id;
      var cls = 'vs-state' + (selected ? ' selected' : '') + (initial ? ' initial' : '') + (s.errors[st.id] ? ' has-error' : '') + (S.dapNode === st.id ? ' dap-hit' : '');
      var h = '<div class="' + cls + '" data-state="' + esc(st.id) + '" style="left:' + st.x + 'px;top:' + st.y + 'px;width:' + g.w + 'px">';
      h += '<div class="vs-state-head">' + toneIcon(vis.icon, vis.tone) + '<span class="vs-node-title">' + esc(st.name || st.id) + '</span>';
      if (initial) h += '<span class="vs-state-tag">Start</span>';
      var hp = Number(st.phase_hp_pct);
      if (isFinite(hp) && hp > 0 && hp < 100) h += '<span class="vs-phase-badge" title="Phase gate">&lt;= ' + hp + '% HP</span>';
      h += '</div><div class="vs-state-rows">';
      h += '<div class="vs-srow"><span class="vs-skey">Anim</span><span class="vs-sval mono">' + esc(st.anim || '-') + '</span></div>';
      h += '<div class="vs-srow"><span class="vs-skey">Cooldown</span><span class="vs-sval">' + (Number(st.cooldown_ms) > 0 ? esc(String(st.cooldown_ms)) + ' ms' : 'None') + '</span></div>';
      var acts = [];
      (st.entry_actions || []).forEach(function (a) { acts.push({ tag: 'Enter', a: a }); });
      (st.tick_actions || []).forEach(function (a) { acts.push({ tag: 'Tick', a: a }); });
      acts.slice(0, 3).forEach(function (x) {
        var call = actionCall(x.a);
        var def = S.catIndex[call];
        var tone = def ? def.tone : 'muted', ic = def ? def.icon : 'circle-dot';
        h += '<div class="vs-srow vs-sact"><span class="vs-skey">' + x.tag + '</span>' + toneIcon(ic, tone) + '<span class="vs-sval" title="' + esc(call) + '">' + esc(def ? def.name : call) + '</span></div>';
      });
      if (acts.length > 3) h += '<div class="vs-srow vs-smore">+' + (acts.length - 3) + ' more actions</div>';
      h += '</div><span class="vs-state-in" aria-hidden="true"></span><span class="vs-state-out" data-state-out="' + esc(st.id) + '" title="Drag to another state to add a transition"></span>';
      if (s.errors[st.id]) h += '<span class="vs-node-err" title="' + esc(s.errors[st.id]) + '">' + icon('triangle-alert') + '</span>';
      h += '</div>';
      return h;
    }
    function transEnds(t, idxInPair) {
      var a = findState(t.from), b = findState(t.to);
      if (!a || !b) return null;
      var ga = stateGeom(a), gb = stateGeom(b);
      var back = (b.x + gb.w * 0.5 < a.x + ga.w * 0.5);
      var laneOff = ((idxInPair || 0) * 18) + (back ? 16 : -10);
      var x1 = back ? a.x : (a.x + ga.w);
      var x2 = back ? (b.x + gb.w) : b.x;
      var y1 = a.y + clamp(ga.h * 0.5 + laneOff, 16, ga.h - 16);
      var y2 = b.y + clamp(gb.h * 0.5 + laneOff, 16, gb.h - 16);
      return { x1: x1, y1: y1, x2: x2, y2: y2, back: back };
    }
    function transPath(e) {
      if (!e.back && e.x2 >= e.x1) return wirePath(e.x1, e.y1, e.x2, e.y2);
      var c = Math.max(54, Math.abs(e.x2 - e.x1) * 0.34);
      var bow = e.back ? 32 : 44;
      return 'M' + e.x1 + ' ' + e.y1 + ' C' + (e.x1 - c) + ' ' + (e.y1 + bow) + ' ' + (e.x2 + c) + ' ' + (e.y2 + bow) + ' ' + e.x2 + ' ' + e.y2;
    }
    function evalCubic(p0, p1, p2, p3, u) {
      var v = 1 - u;
      return v * v * v * p0 + 3 * v * v * u * p1 + 3 * v * u * u * p2 + u * u * u * p3;
    }
    function transMid(e, uOpt) {
      var u = uOpt === undefined ? (e.back ? 0.36 : 0.62) : uOpt;
      if (!e.back && e.x2 >= e.x1) {
        var dx = e.x2 - e.x1, cf = Math.max(40, Math.abs(dx) * 0.5);
        return { x: evalCubic(e.x1, e.x1 + cf, e.x2 - cf, e.x2, u), y: evalCubic(e.y1, e.y1, e.y2, e.y2, u) };
      }
      var cb = Math.max(54, Math.abs(e.x2 - e.x1) * 0.34), bow = e.back ? 32 : 44;
      return { x: evalCubic(e.x1, e.x1 - cb, e.x2 + cb, e.x2, u), y: evalCubic(e.y1, e.y1 + bow, e.y2 + bow, e.y2, u) };
    }
    function pairIndex() {
      var s = S.cur.fsm, counts = {}, idx = {};
      s.doc.transitions.forEach(function (t) {
        var k = t.from < t.to ? t.from + '|' + t.to : t.to + '|' + t.from;
        counts[k] = (counts[k] || 0);
        idx[t.id] = counts[k];
        counts[k]++;
      });
      return idx;
    }
    function fsmTransSvg() {
      var s = S.cur.fsm, h = '', pidx = pairIndex();
      s.doc.transitions.forEach(function (t) {
        if (t.from === t.to) return;
        var e = transEnds(t, pidx[t.id]);
        if (!e) return;
        var d = transPath(e);
        var sel = S.sel.wires.indexOf(t.id) >= 0;
        h += '<g class="vs-wire-g vs-trans-g' + (sel ? ' selected' : '') + '" data-wire="' + esc(t.id) + '"><path class="vs-wire-hit" d="' + d + '"></path>' +
          '<path class="vs-wire vs-trans" d="' + d + '" marker-end="url(#' + (sel ? 'vsArrowSel' : 'vsArrow') + ')"></path></g>';
      });
      return h;
    }
    function positionTransLabels() {
      var s = S.cur.fsm, pidx = pairIndex();
      var labels = els.world.querySelectorAll('.vs-trans-label');
      var placed = [];
      for (var i = 0; i < labels.length; i++) {
        var id = labels[i].getAttribute('data-wire');
        var t = null;
        s.doc.transitions.forEach(function (x) { if (x.id === id) t = x; });
        if (!t) continue;
        var e = transEnds(t, pidx[t.id]);
        if (!e) continue;
        var u = e.back ? 0.34 : 0.64;
        var m = transMid(e, u);
        /* Nudge vertically if another label sits within 22px vertically and 76px horizontally */
        for (var tries = 0; tries < 5; tries++) {
          var hit = false;
          for (var j = 0; j < placed.length; j++) {
            if (Math.abs(placed[j].x - m.x) < 78 && Math.abs(placed[j].y - m.y) < 21) { hit = true; break; }
          }
          if (!hit) break;
          m.y += (e.back ? 21 : -21);
        }
        placed.push(m);
        labels[i].style.left = Math.round(m.x) + 'px';
        labels[i].style.top = Math.round(m.y) + 'px';
      }
    }
    function renderFsm() {
      var s = S.cur.fsm;
      var rects = itemRects();
      var h = svgOpen(rects) + fsmTransSvg() + '<path class="vs-wire vs-wire-temp" id="vsTempWire" d=""></path></svg>';
      s.doc.states.forEach(function (st) { h += stateHtml(st); });
      s.doc.transitions.forEach(function (t) {
        if (t.from === t.to) return;
        var sel = S.sel.wires.indexOf(t.id) >= 0;
        h += '<button type="button" class="vs-trans-label' + (sel ? ' selected' : '') + '" data-wire="' + esc(t.id) + '" title="Priority ' + esc(String(t.priority)) + ': ' + esc(condLabel(t.condition)) + '">' +
          '<span class="vs-prio">' + esc(String(t.priority)) + '</span>' + esc(condLabel(t.condition)) + '</button>';
      });
      els.world.innerHTML = h;
      positionTransLabels();
    }

    /* ---------------- rendering: shell ---------------- */
    function renderAll() {
      if (!els.world) return;
      var s = sess();
      if (S.overview && S.mode === 'logic') {
        els.canvas.hidden = true;
        els.overview.hidden = false;
        renderOverview();
      } else {
        els.canvas.hidden = false;
        els.overview.hidden = true;
        if (!s) {
          els.world.innerHTML = '';
        } else if (S.mode === 'logic') {
          renderLogic();
        } else {
          renderFsm();
        }
      }
      applyView();
      renderToolbar();
      renderDocSelect();
      renderStrip();
    }
    function renderToolbar() {
      if (els.modeLogic) {
        els.modeLogic.classList.toggle('active', S.mode === 'logic');
        els.modeLogic.setAttribute('aria-selected', S.mode === 'logic' ? 'true' : 'false');
      }
      if (els.modeFsm) {
        els.modeFsm.classList.toggle('active', S.mode === 'fsm');
        els.modeFsm.setAttribute('aria-selected', S.mode === 'fsm' ? 'true' : 'false');
      }
      if (els.addLabel) els.addLabel.textContent = S.mode === 'logic' ? 'Add Node' : 'Add State';
      var inOverview = !!(S.overview && S.mode === 'logic');
      if (els.compile) {
        els.compile.disabled = inOverview || !sess();
        els.compile.textContent = sess() && sess().compiling ? 'Compiling...' : 'Compile Lua';
      }
      if (els.add) els.add.disabled = inOverview;
      if (els.layout) els.layout.disabled = inOverview;
      if (els.fit) els.fit.disabled = inOverview;
    }
    function renderDocSelect() {
      var sel = els.docSelect;
      if (!sel) return;
      var s = sess();
      var cur = S.overview && S.mode === 'logic' ? '__overview__' : (s ? (s.relPath || '__untitled__') : '');
      var h = '';
      if (S.overview && S.mode === 'logic') h += '<option value="__overview__">Script: ' + esc(S.overview.relPath) + '</option>';
      if (s && (s.unsaved || !s.relPath)) {
        h += '<option value="' + esc(s.relPath || '__untitled__') + '">' + esc(baseName(s.relPath) || s.doc.name || 'untitled') + ' (unsaved)</option>';
      }
      function group(label, list, kind) {
        if (!list.length) return '';
        var g = '<optgroup label="' + label + '">';
        list.forEach(function (rel) {
          var ss = S.cur[kind];
          var dirty = ss && ss.relPath === rel && ss.dirty && !ss.unsaved;
          g += '<option value="' + esc(rel) + '">' + esc(baseName(rel)) + (dirty ? ' *' : '') + '</option>';
        });
        return g + '</optgroup>';
      }
      var logicList = S.docs.logic.filter(function (r) { return !(s && s.unsaved && s.relPath === r); });
      var fsmList = S.docs.fsm.filter(function (r) { return !(s && s.unsaved && s.relPath === r); });
      h += group('Logic graphs', logicList, 'logic');
      h += group('State machines', fsmList, 'fsm');
      h += '<option value="__new__">' + (S.mode === 'logic' ? 'New Graph...' : 'New State Machine...') + '</option>';
      sel.innerHTML = h;
      sel.value = cur || '__new__';
      if (sel.value !== cur && cur) sel.selectedIndex = 0;
    }
    function renderStrip() {
      var st = els.strip;
      if (!st) return;
      var s = sess();
      if (S.overview && S.mode === 'logic') {
        st.innerHTML = '<span class="vs-strip-muted">Read-only overview. Hand-written Lua is never overwritten.</span>';
        return;
      }
      if (!s) { st.innerHTML = '<span class="vs-strip-muted">Open or create a graph.</span>'; return; }
      if (S.mode === 'logic' && S.sel.nodes.length === 1) {
        var n = findNode(S.sel.nodes[0]);
        if (n) {
          var d = nodeDef(n);
          st.innerHTML = toneIcon(d.icon, d.tone) + '<span class="vs-strip-title">' + esc(n.label || d.name) + '</span>' +
            '<span class="vs-realm vs-realm-' + esc(d.realm) + '">' + esc(REALM_LABEL[d.realm] || d.realm) + '</span>' +
            '<span class="vs-strip-muted vs-strip-doc" title="' + esc(d.doc) + '">' + esc(d.doc || n.type) + '</span>' +
            '<button type="button" class="btn st-btn small" data-vs-act="props">Properties</button>' +
            '<button type="button" class="btn st-btn small" data-vs-act="jump">Jump to Lua</button>';
          return;
        }
      }
      if (S.mode === 'fsm' && S.sel.nodes.length === 1) {
        var stt = findState(S.sel.nodes[0]);
        if (stt) {
          var vis = stateVisual(stt);
          st.innerHTML = toneIcon(vis.icon, vis.tone) + '<span class="vs-strip-title">' + esc(stt.name || stt.id) + '</span>' +
            '<span class="vs-strip-muted vs-strip-doc">' + esc((stt.anim || 'no anim') + ' - ' + s.doc.transitions.filter(function (t) { return t.from === stt.id; }).length + ' outgoing') + '</span>' +
            '<button type="button" class="btn st-btn small" data-vs-act="props">Properties</button>' +
            '<button type="button" class="btn st-btn small" data-vs-act="jump">Jump to Lua</button>';
          return;
        }
      }
      var parts = [];
      if (S.mode === 'logic') parts.push(s.doc.nodes.length + ' nodes', s.doc.wires.length + ' wires');
      else parts.push(s.doc.states.length + ' states', s.doc.transitions.length + ' transitions');
      var outRel = s.outPrimaryRel || s.doc.output;
      st.innerHTML = '<span class="vs-strip-muted">' + esc(parts.join(', ')) + '</span>' +
        '<span class="vs-strip-path mono" title="Compiled output">' + esc(outRel || '') + '</span>' +
        '<span class="vs-strip-state">' + (s.unsaved ? 'Not saved' : (s.dirty ? 'Unsaved changes' : (s.sourcemap ? 'Compiled' : 'Saved'))) + '</span>' +
        (S.catalogFallback ? '<span class="vs-strip-muted" title="The host catalog is empty; using the built-in node set.">Built-in catalog</span>' : '');
    }

    /* ---------------- hint ---------------- */
    function hint(text, tone) {
      if (!els.hint) return;
      clearTimeout(S.hintTimer);
      if (!text) { els.hint.hidden = true; return; }
      els.hint.textContent = text;
      els.hint.className = 'vs-hint' + (tone ? ' ' + tone : '');
      els.hint.hidden = false;
      S.hintTimer = setTimeout(function () { els.hint.hidden = true; }, tone === 'warn' ? 4200 : 2600);
    }

    /* ---------------- selection & inspector ---------------- */
    function pruneSelection() {
      var s = sess();
      if (!s) { S.sel = { nodes: [], wires: [] }; return; }
      if (S.mode === 'logic') {
        S.sel.nodes = S.sel.nodes.filter(function (id) { return !!findNode(id); });
        S.sel.wires = S.sel.wires.filter(function (id) { return s.doc.wires.some(function (w) { return w.id === id; }); });
      } else {
        S.sel.nodes = S.sel.nodes.filter(function (id) { return !!findState(id); });
        S.sel.wires = S.sel.wires.filter(function (id) { return s.doc.transitions.some(function (t) { return t.id === id; }); });
      }
    }
    function setSelection(nodes, wires) {
      S.sel = { nodes: nodes.slice(), wires: (wires || []).slice() };
      paintSelection();
      renderStrip();
      pushInspector();
    }
    function paintSelection() {
      if (!els.world) return;
      var ns = els.world.querySelectorAll('[data-node],[data-state]');
      for (var i = 0; i < ns.length; i++) {
        var id = ns[i].getAttribute('data-node') || ns[i].getAttribute('data-state');
        ns[i].classList.toggle('selected', S.sel.nodes.indexOf(id) >= 0);
      }
      var ws = els.world.querySelectorAll('[data-wire]');
      for (var j = 0; j < ws.length; j++) ws[j].classList.toggle('selected', S.sel.wires.indexOf(ws[j].getAttribute('data-wire')) >= 0);
      if (S.mode === 'fsm') {
        var paths = els.world.querySelectorAll('.vs-trans-g');
        for (var k = 0; k < paths.length; k++) {
          var p = paths[k].querySelector('.vs-trans');
          if (p) p.setAttribute('marker-end', 'url(#' + (paths[k].classList.contains('selected') ? 'vsArrowSel' : 'vsArrow') + ')');
        }
      }
    }
    var NODE_CATS = [
      { id: 'node', label: 'Node', icon: 'workflow', tone: 'gold' },
      { id: 'inputs', label: 'Inputs', icon: 'sliders', tone: 'blue' },
      { id: 'code', label: 'Custom Lua', icon: 'terminal', tone: 'blue' },
      { id: 'graph', label: 'Graph', icon: 'workflow', tone: 'teal' },
      { id: 'tile', label: 'Custom SnapMap Tile', icon: 'puzzle', tone: 'module' },
      { id: 'state', label: 'State', icon: 'brain', tone: 'rust' },
      { id: 'actions', label: 'Enemy SDK Actions', icon: 'skull', tone: 'rust' },
      { id: 'transition', label: 'Transition', icon: 'workflow', tone: 'teal' }
    ];
    function fieldKindFor(type) {
      if (type === 'number') return 'number';
      if (type === 'boolean') return 'bool';
      return 'string';
    }
    function inspectorSpec() {
      var s = sess();
      if (!s) return null;
      var fields = [], title = '', ic = 'workflow', tone = 'teal', onCommit;
      if (S.mode === 'logic' && S.sel.nodes.length === 1) {
        var n = findNode(S.sel.nodes[0]);
        if (!n) return null;
        var d = nodeDef(n);
        title = (n.label || d.name);
        ic = d.icon; tone = d.tone;
        fields.push({ key: 'id', label: 'Node id', value: n.id, kind: 'readonly', cat: 'node' });
        fields.push({ key: 'type', label: 'Type', value: n.type, kind: 'readonly', cat: 'node' });
        fields.push({ key: 'realm', label: 'Runs on', value: REALM_LABEL[d.realm] || d.realm, kind: 'readonly', cat: 'node' });
        fields.push({ key: 'label', label: 'Label', value: n.label || '', kind: 'string', cat: 'node', hint: 'Optional display name' });
        d.inputs.forEach(function (p) {
          if (p.type === 'exec') return;
          var wired = isPinWired(n.id, p.id, 'in');
          var v = n.params[p.id] !== undefined ? n.params[p.id] : (p['default'] !== undefined ? p['default'] : '');
          if (wired) {
            fields.push({ key: 'param.' + p.id, label: p.name || p.id, value: 'Wired', kind: 'readonly', cat: 'inputs' });
          } else if (n.type === 'flow.compare' && p.id === 'op') {
            fields.push({ key: 'param.op', label: 'Operator', value: String(v), options: ['<', '<=', '==', '~=', '>=', '>'], cat: 'inputs' });
          } else {
            var fk = fieldKindFor(p.type);
            var fv = fk === 'bool' ? ((v === true || v === 'true' || v === 1 || v === 'yes') ? 'true' : 'false') : String(v);
            fields.push({ key: 'param.' + p.id, label: p.name || p.id, value: fv, kind: fk, cat: 'inputs', hint: p.type });
          }
        });
        if (d.kind === 'lua') fields.push({ key: 'param.code', label: 'Lua snippet', value: String(n.params.code || ''), kind: 'text', cat: 'code' });
        onCommit = function (key, value) {
          var node = findNode(n.id);
          if (!node) return;
          checkpoint();
          if (key === 'label') node.label = value;
          else if (key.indexOf('param.') === 0) {
            var pid = key.slice(6), pt = pinType(node, pid, 'in');
            node.params[pid] = coerce(value, pt);
          }
          markDirty();
          renderAll();
          pushInspector();
        };
      } else if (S.mode === 'logic' && S.sel.wires.length === 1) {
        var w = null;
        s.doc.wires.forEach(function (x) { if (x.id === S.sel.wires[0]) w = x; });
        if (!w) return null;
        var a = findNode(w.from.node), b = findNode(w.to.node);
        title = 'Wire ' + w.id;
        fields.push({ key: 'from', label: 'From', value: (a ? (a.label || nodeDef(a).name) : w.from.node) + ' . ' + w.from.pin, kind: 'readonly', cat: 'node' });
        fields.push({ key: 'to', label: 'To', value: (b ? (b.label || nodeDef(b).name) : w.to.node) + ' . ' + w.to.pin, kind: 'readonly', cat: 'node' });
        fields.push({ key: 'type', label: 'Type', value: a ? pinType(a, w.from.pin, 'out') : '', kind: 'readonly', cat: 'node' });
        onCommit = function () {};
      } else if (S.mode === 'fsm' && S.sel.nodes.length === 1) {
        var st = findState(S.sel.nodes[0]);
        if (!st) return null;
        var vis = stateVisual(st);
        title = st.name || st.id; ic = vis.icon; tone = vis.tone;
        fields.push({ key: 'id', label: 'State id', value: st.id, kind: 'readonly', cat: 'state' });
        fields.push({ key: 'name', label: 'Name', value: st.name || '', kind: 'string', cat: 'state' });
        fields.push({ key: 'anim', label: 'Animation', value: st.anim || '', kind: 'string', cat: 'state' });
        fields.push({ key: 'cooldown_ms', label: 'Cooldown (ms)', value: String(st.cooldown_ms || 0), kind: 'number', cat: 'state' });
        fields.push({ key: 'phase_hp_pct', label: 'Phase gate (HP %)', value: String(st.phase_hp_pct === undefined ? 100 : st.phase_hp_pct), kind: 'number', cat: 'state' });
        fields.push({ key: 'initial', label: 'Start state', value: s.doc.initial === st.id ? 'true' : 'false', kind: 'bool', cat: 'state' });
        fields.push({ key: 'entry_actions', label: 'On enter', value: formatActions(st.entry_actions), kind: 'text', cat: 'actions', hint: 'One call per line: enemy.play_anim anim=melee' });
        fields.push({ key: 'tick_actions', label: 'On tick', value: formatActions(st.tick_actions), kind: 'text', cat: 'actions' });
        fields.push({ key: 'exit_actions', label: 'On exit', value: formatActions(st.exit_actions), kind: 'text', cat: 'actions' });
        onCommit = function (key, value) {
          var x = findState(st.id);
          if (!x) return;
          checkpoint();
          if (key === 'initial') { if (value === 'true' || value === 'yes') s.doc.initial = x.id; }
          else if (key === 'cooldown_ms' || key === 'phase_hp_pct') x[key] = Number(value) || 0;
          else if (/_actions$/.test(key)) x[key] = parseActions(value);
          else x[key] = value;
          markDirty();
          renderAll();
          pushInspector();
        };
      } else if (S.mode === 'fsm' && S.sel.wires.length === 1) {
        var t = null;
        s.doc.transitions.forEach(function (x) { if (x.id === S.sel.wires[0]) t = x; });
        if (!t) return null;
        var opts = s.doc.states.map(function (x) { return { value: x.id, label: x.name || x.id }; });
        title = 'Transition ' + condLabel(t.condition);
        fields.push({ key: 'from', label: 'From', value: t.from, options: opts, cat: 'transition' });
        fields.push({ key: 'to', label: 'To', value: t.to, options: opts, cat: 'transition' });
        fields.push({ key: 'priority', label: 'Priority', value: String(t.priority), kind: 'number', cat: 'transition', hint: 'Lower runs first' });
        fields.push({ key: 'cond.type', label: 'Condition', value: t.condition.type, options: COND_TYPES, cat: 'transition' });
        var ct = t.condition.type;
        if (ct === 'custom_lua') fields.push({ key: 'cond.value', label: 'Lua expression', value: String(t.condition.value || ''), kind: 'text', cat: 'transition' });
        else if (ct !== 'has_los' && ct !== 'pain_taken') fields.push({ key: 'cond.value', label: ct === 'hp_pct_le' ? 'Health %' : (ct === 'timer_ms' ? 'Milliseconds' : 'Distance (u)'), value: String(t.condition.value === undefined ? '' : t.condition.value), kind: 'number', cat: 'transition' });
        onCommit = function (key, value) {
          checkpoint();
          if (key === 'priority') t.priority = Number(value) || 0;
          else if (key === 'cond.type') {
            t.condition.type = value;
            if (value === 'has_los' || value === 'pain_taken') t.condition.value = true;
            else if (value === 'custom_lua') t.condition.value = 'true';
            else if (typeof t.condition.value !== 'number') t.condition.value = value === 'hp_pct_le' ? 50 : (value === 'timer_ms' ? 1000 : 280);
          } else if (key === 'cond.value') t.condition.value = t.condition.type === 'custom_lua' ? value : (Number(value) || 0);
          else t[key] = value;
          markDirty();
          renderAll();
          pushInspector();
        };
      } else {
        var doc = s.doc;
        title = baseName(s.relPath) || doc.name || 'Graph';
        fields.push({ key: 'name', label: 'Name', value: doc.name || '', kind: 'string', cat: 'graph' });
        fields.push({ key: 'output', label: 'Lua output', value: doc.output || '', kind: 'string', cat: 'graph', hint: 'Generated script path' });
        if (S.mode === 'logic') {
          fields.push({ key: 'auto_host_guard', label: 'Auto host guard', value: doc.auto_host_guard ? 'true' : 'false', kind: 'bool', cat: 'graph', hint: 'Wrap server-only actions in shared hooks with net.is_host()' });
          fields.push({ key: 'tile.enabled', label: 'Emit SnapMap tile', value: doc.custom_snapmap_tile.enabled ? 'true' : 'false', kind: 'bool', cat: 'tile' });
          fields.push({ key: 'tile.slug', label: 'Tile slug', value: doc.custom_snapmap_tile.slug || '', kind: 'string', cat: 'tile' });
          fields.push({ key: 'tile.label', label: 'Toybox label', value: doc.custom_snapmap_tile.label || '', kind: 'string', cat: 'tile' });
        } else {
          fields.push({ key: 'target_decl', label: 'Target actor decl', value: doc.target_decl || '', kind: 'string', cat: 'graph' });
          fields.push({ key: 'initial', label: 'Start state', value: doc.initial || '', options: doc.states.map(function (x) { return { value: x.id, label: x.name || x.id }; }), cat: 'graph' });
        }
        onCommit = function (key, value) {
          checkpoint();
          if (key === 'auto_host_guard') doc.auto_host_guard = (value === 'true' || value === 'yes');
          else if (key === 'tile.enabled') doc.custom_snapmap_tile.enabled = (value === 'true' || value === 'yes');
          else if (key === 'tile.slug') doc.custom_snapmap_tile.slug = value;
          else if (key === 'tile.label') doc.custom_snapmap_tile.label = value;
          else doc[key] = value;
          markDirty();
          renderAll();
          pushInspector();
        };
      }
      return { owner: 'logic', title: title, icon: ic, tone: tone, fields: fields, categories: NODE_CATS, onCommit: onCommit };
    }
    function coerce(value, type) {
      if (type === 'number') { var n = Number(value); return isFinite(n) && String(value).trim() !== '' ? n : value; }
      if (type === 'boolean') return value === 'true' || value === 'yes' || value === true;
      return value;
    }
    function pushInspector() {
      if (!S.active && !host.isInspectorOwner('logic')) return;
      if (S.overview && S.mode === 'logic') { host.setInspector(null); return; }
      host.setInspector(inspectorSpec());
    }

    /* ---------------- mutations ---------------- */
    function addNodeAt(type, wx, wy, pending) {
      var s = S.cur.logic;
      if (!s) return null;
      var def = S.catIndex[type];
      if (!def) return null;
      checkpoint();
      var id = nextId('n', s.doc.nodes);
      var params = {};
      def.inputs.forEach(function (p) {
        if (p.type !== 'exec' && p['default'] !== undefined) params[p.id] = coerce(p['default'], p.type);
      });
      if (def.kind === 'lua') params.code = '-- custom Lua\nresult = value';
      var n = { id: id, type: type, x: snap(wx), y: snap(wy), params: params };
      s.doc.nodes.push(n);
      if (pending) {
        var list = pending.dir === 'out' ? def.inputs : def.outputs;
        for (var i = 0; i < list.length; i++) {
          var a = { node: pending.node, pin: pending.pin, dir: pending.dir };
          var b = { node: id, pin: list[i].id, dir: pending.dir === 'out' ? 'in' : 'out' };
          var c = canConnect(a, b);
          if (c.ok) {
            s.doc.wires = s.doc.wires.filter(function (w) {
              if (c.type === 'exec') return !(w.from.node === c.out.node && w.from.pin === c.out.pin);
              return !(w.to.node === c.inn.node && w.to.pin === c.inn.pin);
            });
            s.doc.wires.push({ id: nextId('w', s.doc.wires), from: { node: c.out.node, pin: c.out.pin }, to: { node: c.inn.node, pin: c.inn.pin } });
            break;
          }
        }
      }
      markDirty();
      renderAll();
      setSelection([id], []);
      return id;
    }
    function addStateAt(preset, wx, wy) {
      var s = S.cur.fsm;
      if (!s) return null;
      checkpoint();
      var base = slugify(preset.name);
      var id = base, k = 2;
      while (findState(id)) { id = base + '_' + k; k++; }
      var st = { id: id, name: preset.name, anim: preset.anim, cooldown_ms: preset.cooldown, phase_hp_pct: preset.hp,
        entry_actions: parseActions(preset.act), tick_actions: [], exit_actions: [], x: snap(wx), y: snap(wy) };
      s.doc.states.push(st);
      if (!s.doc.initial) s.doc.initial = id;
      markDirty();
      renderAll();
      setSelection([id], []);
      return id;
    }
    function deleteSelection() {
      var s = sess();
      if (!s || (!S.sel.nodes.length && !S.sel.wires.length)) return false;
      checkpoint();
      if (S.mode === 'logic') {
        var nodes = S.sel.nodes, wires = S.sel.wires;
        s.doc.nodes = s.doc.nodes.filter(function (n) { return nodes.indexOf(n.id) < 0; });
        s.doc.wires = s.doc.wires.filter(function (w) { return wires.indexOf(w.id) < 0 && nodes.indexOf(w.from.node) < 0 && nodes.indexOf(w.to.node) < 0; });
      } else {
        var st = S.sel.nodes, tr = S.sel.wires;
        s.doc.states = s.doc.states.filter(function (x) { return st.indexOf(x.id) < 0; });
        s.doc.transitions = s.doc.transitions.filter(function (t) { return tr.indexOf(t.id) < 0 && st.indexOf(t.from) < 0 && st.indexOf(t.to) < 0; });
        if (st.indexOf(s.doc.initial) >= 0) s.doc.initial = s.doc.states.length ? s.doc.states[0].id : '';
      }
      S.sel = { nodes: [], wires: [] };
      markDirty();
      renderAll();
      pushInspector();
      return true;
    }

    /* ---------------- add-node popover ---------------- */
    function openAddPop(wx, wy, pending, anchorClient) {
      var pop = els.addPop;
      if (!pop) return;
      if (wx === undefined) {
        var c = els.canvas;
        var v = view();
        wx = ((c.clientWidth || 400) / 2 - v.panX) / v.zoom - 100;
        wy = ((c.clientHeight || 300) / 2 - v.panY) / v.zoom - 40;
      }
      S.addPop = { open: true, items: [], sel: 0, worldX: wx, worldY: wy, pending: pending || null };
      pop.hidden = false;
      if (anchorClient) {
        var pr = els.root.getBoundingClientRect();
        pop.style.left = Math.max(4, Math.min(anchorClient.x - pr.left, pr.width - 340)) + 'px';
        pop.style.top = Math.max(34, Math.min(anchorClient.y - pr.top, pr.height - 300)) + 'px';
      } else {
        var br = els.add.getBoundingClientRect(), rr = els.root.getBoundingClientRect();
        pop.style.left = Math.max(4, Math.min(br.left - rr.left, rr.width - 340)) + 'px';
        pop.style.top = (br.bottom - rr.top + 4) + 'px';
      }
      els.add.setAttribute('aria-expanded', 'true');
      if (els.addSearch) { els.addSearch.value = ''; }
      renderAddList();
      setTimeout(function () { if (els.addSearch) els.addSearch.focus(); }, 0);
    }
    function closeAddPop() {
      if (!els.addPop || els.addPop.hidden) return;
      els.addPop.hidden = true;
      S.addPop.open = false;
      els.add.setAttribute('aria-expanded', 'false');
    }
    function renderAddList() {
      var list = els.addList;
      if (!list) return;
      var q = els.addSearch ? els.addSearch.value.trim() : '';
      var catF = els.addCat ? els.addCat.value : '';
      var realmF = els.addRealm ? els.addRealm.value : '';
      var items = [];
      if (S.mode === 'fsm') {
        STATE_PRESETS.forEach(function (p) {
          var m = q ? host.fuzzyMatch(q, p.name) : { score: 0, idx: [] };
          if (!m) return;
          var vis = stateVisual({ id: p.name, name: p.name });
          items.push({ kind: 'state', preset: p, label: p.name, detail: p.anim || 'Custom', icon: vis.icon, tone: vis.tone, score: m.score, idx: m.idx, cat: 'State presets' });
        });
      } else {
        var pending = S.addPop.pending;
        S.catList.forEach(function (d) {
          if (catF && d.category !== catF) return;
          if (realmF && d.realm !== realmF) return;
          var m = null;
          if (q) {
            m = host.fuzzyMatch(q, d.name);
            var md = host.fuzzyMatch(q, d.id + ' ' + d.domain + ' ' + (REALM_LABEL[d.realm] || ''));
            if (md && (!m || md.score * 0.6 > m.score)) m = { score: md.score * 0.6, idx: [] };
            if (!m) return;
          } else m = { score: 0, idx: [] };
          if (pending) {
            var list2 = pending.dir === 'out' ? d.inputs : d.outputs;
            var ok = list2.some(function (p) { return typeCompatible(pending.dir === 'out' ? pending.type : p.type, pending.dir === 'out' ? p.type : pending.type); });
            if (!ok) return;
          }
          var ct = catTone(d.category);
          items.push({ kind: 'node', def: d, label: d.name, detail: d.id, icon: d.icon, tone: d.tone, realm: d.realm, client_callable: !!d.client_callable, score: m.score, idx: m.idx, cat: ct ? ct.name : humanize(d.category) });
        });
      }
      if (q) items.sort(function (a, b) { return b.score - a.score; });
      var totalMatched = items.length;
      if (items.length > 2500) items = items.slice(0, 2500);
      S.addPop.items = items;
      S.addPop.sel = 0;
      var h = '', lastCat = null;
      items.forEach(function (it, i) {
        if (!q && it.cat !== lastCat) { h += '<div class="vs-add-group">' + esc(it.cat) + '</div>'; lastCat = it.cat; }
        var rLbl = (it.realm === 'server' && it.client_callable) ? 'Host (Client Read)' : (it.realm === 'server' ? 'Host' : (REALM_LABEL[it.realm] || it.realm));
        h += '<button type="button" class="vs-add-item" data-add-idx="' + i + '" role="option">' + toneIcon(it.icon, it.tone) +
          '<span class="vs-add-label">' + highlightIdx(it.label, it.idx) + '</span>' +
          '<span class="vs-add-detail">' + esc(it.detail) + '</span>' +
          (it.realm ? '<span class="vs-realm vs-realm-' + esc(it.realm) + '">' + esc(rLbl) + '</span>' : '') + '</button>';
      });
      if (!items.length) h = '<div class="vs-add-empty">No matching nodes.</div>';
      list.innerHTML = h;
      if (els.addCount) els.addCount.textContent = totalMatched + (S.mode === 'fsm' ? ' presets' : ' of ' + S.catList.length + ' nodes');
      syncAddSel();
    }
    function highlightIdx(text, idx) {
      if (!idx || !idx.length) return esc(text);
      var set = {}, out = '', open = false;
      idx.forEach(function (i) { set[i] = true; });
      for (var c = 0; c < text.length; c++) {
        if (set[c] && !open) { out += '<b>'; open = true; }
        if (!set[c] && open) { out += '</b>'; open = false; }
        out += esc(text.charAt(c));
      }
      return out + (open ? '</b>' : '');
    }
    function syncAddSel() {
      var nodes = els.addList.querySelectorAll('.vs-add-item');
      for (var i = 0; i < nodes.length; i++) {
        var on = i === S.addPop.sel;
        nodes[i].classList.toggle('selected', on);
        if (on && nodes[i].scrollIntoView) nodes[i].scrollIntoView({ block: 'nearest' });
      }
    }
    function chooseAdd(i) {
      var it = S.addPop.items[i];
      if (!it) return;
      var wx = S.addPop.worldX, wy = S.addPop.worldY, pending = S.addPop.pending;
      closeAddPop();
      if (it.kind === 'state') addStateAt(it.preset, wx, wy);
      else addNodeAt(it.def.id, wx, wy, pending);
      if (els.canvas) els.canvas.focus();
    }

    /* ---------------- new doc popover ---------------- */
    function openNewPop() {
      var pop = els.newPop;
      if (!pop) return;
      var tpls = S.mode === 'logic' ? LOGIC_TEMPLATES : FSM_TEMPLATES;
      els.newTitle.textContent = S.mode === 'logic' ? 'New Logic Graph' : 'New State Machine';
      els.newTemplate.innerHTML = tpls.map(function (t) { return '<option value="' + t.id + '">' + esc(t.label) + '</option>'; }).join('');
      var existing = S.mode === 'logic' ? S.docs.logic : S.docs.fsm;
      var base = S.mode === 'logic' ? 'weapon_proc' : 'boss_brain', name = base, k = 2;
      while (existing.some(function (r) { return baseName(r) === name; })) { name = base + '_' + k; k++; }
      els.newName.value = name;
      pop.hidden = false;
      var br = els.docSelect.getBoundingClientRect(), rr = els.root.getBoundingClientRect();
      pop.style.left = Math.max(4, br.left - rr.left) + 'px';
      pop.style.top = (br.bottom - rr.top + 4) + 'px';
      setTimeout(function () { els.newName.focus(); els.newName.select(); }, 0);
    }
    function closeNewPop() { if (els.newPop) els.newPop.hidden = true; renderDocSelect(); }
    function createDoc(kind, name, templateId, targetDecl) {
      var slug = slugify(name);
      var relPath = kind === 'logic' ? '.studio/logic/' + slug + '.graph.json' : '.studio/fsm/' + slug + '.state.json';
      if (S.pendingInit) clearTimeout(S.pendingInit.timer);
      S.pendingInit = { kind: kind, name: slug, template: templateId, relPath: relPath, targetDecl: targetDecl || '', timer: 0 };
      host.post({ cmd: 'vscriptInitDoc', docKind: kind, name: slug, templateId: templateId, targetDecl: targetDecl || '' });
      S.pendingInit.timer = setTimeout(function () { fallbackInit('The host did not scaffold the document.'); }, 2500);
      hint('Creating ' + relPath + '...', '');
    }
    function fallbackInit(reason) {
      var p = S.pendingInit;
      if (!p) return;
      S.pendingInit = null;
      var doc = p.kind === 'logic' ? localLogicTemplate(p.template, p.name) : localFsmTemplate(p.template, p.name);
      if (p.kind === 'fsm' && p.targetDecl) doc.target_decl = p.targetDecl;
      S.overview = null;
      S.mode = p.kind;
      makeSession(p.kind, doc, p.relPath, null, true);
      S.sel = { nodes: [], wires: [] };
      renderAll();
      fitView();
      pushInspector();
      host.logOutput('Built-in starter template ' + p.template + ' -> ' + p.relPath + ' (' + reason + ' Compile Lua saves it.)', 'warn');
    }

    /* ---------------- overview (hand-authored Lua) ---------------- */
    function requestInspect(rel) {
      S.overviewRequest = rel;
      S.overview = { relPath: rel, info: null, loading: true };
      clearTimeout(S.overviewTimer);
      host.post({ cmd: 'vscriptInspectLua', relPath: rel });
      S.overviewTimer = setTimeout(function () {
        if (S.overviewRequest === rel && S.overview && S.overview.loading) {
          applyInspect(rel, localInspect(rel), true);
        }
      }, 1200);
      renderAll();
    }
    function localInspect(rel) {
      var text = host.getOpenRelPath() === rel ? host.getOpenContent() : '';
      var info = { ok: true, local: true, requires: [], events: [], enemies: [], weapons: [], functions: [], api_calls: [], realm_summary: '', has_visual_sidecar: false, node_line_map: {} };
      var lines = String(text || '').split('\n');
      var host_guard = 0, client_calls = 0;
      lines.forEach(function (ln, i) {
        var m;
        var re1 = /require\s*\(?\s*["']([^"']+)["']/g;
        while ((m = re1.exec(ln))) if (info.requires.indexOf(m[1]) < 0) info.requires.push(m[1]);
        if ((m = /\bon\.([A-Za-z_][A-Za-z0-9_]*)\s*\(/.exec(ln))) info.events.push({ name: m[1], line: i + 1 });
        if ((m = /\b(?:enemy|actor)\.define\s*\(\s*["']([^"']+)["']/.exec(ln))) info.enemies.push({ name: m[1], line: i + 1 });
        if ((m = /\bweapon\.define\s*\(\s*["']([^"']+)["']/.exec(ln))) info.weapons.push({ name: m[1], line: i + 1 });
        if ((m = /\bfunction\s+([A-Za-z_][A-Za-z0-9_.:]*)\s*\(/.exec(ln))) info.functions.push({ name: m[1], line: i + 1 });
        var re2 = /\b([a-z_]+)\.([a-z_][a-z0-9_]*)\s*\(/g;
        while ((m = re2.exec(ln))) if (m[1] !== 'on' && m[1] !== 'string' && m[1] !== 'table' && m[1] !== 'math') info.api_calls.push(m[1] + '.' + m[2]);
        if (/net\.is_host\s*\(/.test(ln)) host_guard++;
        if (/\b(hud|audio)\./.test(ln)) client_calls++;
        if ((m = /--\s*@df:node\s+([A-Za-z0-9_]+)/.exec(ln))) { info.has_visual_sidecar = true; info.node_line_map[String(i + 1)] = m[1]; }
      });
      info.realm_summary = host_guard ? host_guard + ' host-guarded block' + (host_guard === 1 ? '' : 's') : 'No host guards found';
      if (client_calls) info.realm_summary += ', ' + client_calls + ' client-side call' + (client_calls === 1 ? '' : 's');
      return info;
    }
    function applyInspect(rel, info, isLocal) {
      clearTimeout(S.overviewTimer);
      info = parseMaybeJson(info) || {};
      if (info.node_line_map) S.lineMaps[rel] = info.node_line_map;
      var sidecar = info.sidecar_rel_path || info.sidecarRelPath || '';
      if (info.has_visual_sidecar && !sidecar) {
        var stem = baseName(rel).replace(/_fsm$/, '');
        S.docs.logic.concat(S.docs.fsm).forEach(function (r) { if (!sidecar && baseName(r) === stem) sidecar = r; });
      }
      if (info.has_visual_sidecar && sidecar) {
        S.overview = null;
        S.overviewRequest = '';
        var already = S.cur.logic && S.cur.logic.relPath === sidecar ? 'logic' : (S.cur.fsm && S.cur.fsm.relPath === sidecar ? 'fsm' : '');
        if (already) { S.mode = already; renderAll(); }
        else host.post({ cmd: 'vscriptLoadDoc', relPath: sidecar });
        return;
      }
      S.overview = { relPath: rel, info: info, loading: false, local: !!isLocal };
      if (S.mode !== 'logic') S.mode = 'logic';
      renderAll();
      pushInspector();
    }
    function listItems(arr) {
      return (arr || []).map(function (x) {
        if (x && typeof x === 'object') return { name: String(x.name || x.event || x.id || x.module || ''), line: x.line || x.start_line || 0, extra: x.realm || '' };
        return { name: String(x), line: 0, extra: '' };
      }).filter(function (x) { return x.name; });
    }
    function renderOverview() {
      var o = S.overview, host_el = els.overview;
      if (!o || !host_el) return;
      if (o.loading) {
        host_el.innerHTML = '<div class="vs-ov-head">' + toneIcon('braces', 'blue') + '<span class="vs-ov-file mono">' + esc(o.relPath) + '</span></div><div class="vs-ov-empty">Inspecting script structure...</div>';
        return;
      }
      var info = o.info || {};
      var calls = listItems(info.api_calls);
      var uniq = {};
      calls.forEach(function (c) { uniq[c.name] = (uniq[c.name] || 0) + 1; });
      var callNames = Object.keys(uniq).sort();
      function section(title, ic, tone, items, emptyText) {
        var h = '<div class="vs-ov-sec"><div class="vs-ov-sec-head">' + toneIcon(ic, tone) + '<span>' + esc(title) + '</span><span class="vs-ov-count">' + items.length + '</span></div>';
        if (!items.length) return h + '<div class="vs-ov-row muted">' + esc(emptyText) + '</div></div>';
        items.slice(0, 40).forEach(function (it) {
          h += '<button type="button" class="vs-ov-row" data-ov-line="' + (it.line || 0) + '"><span class="mono">' + esc(it.name) + '</span>' +
            (it.line ? '<span class="vs-ov-line">Ln ' + it.line + '</span>' : '') + '</button>';
        });
        if (items.length > 40) h += '<div class="vs-ov-row muted">+' + (items.length - 40) + ' more</div>';
        return h + '</div>';
      }
      var stem = baseName(o.relPath);
      var h = '<div class="vs-ov-head">' + toneIcon('braces', 'blue') + '<span class="vs-ov-file mono">' + esc(o.relPath) + '</span>' +
        '<span class="vs-ov-realm">' + esc(typeof info.realm_summary === 'string' ? info.realm_summary : (info.realm_summary ? JSON.stringify(info.realm_summary) : '')) + '</span></div>';
      h += '<div class="vs-ov-note">This script was written by hand and has no visual graph. The overview is read-only. ' +
        'Create Visual Graph adds <span class="mono">.studio/logic/' + esc(stem) + '_visual.graph.json</span>, compiling to <span class="mono">scripts/' + esc(stem) + '_visual.lua</span>; ' +
        '<span class="mono">' + esc(o.relPath) + '</span> is never overwritten.' + (o.local ? ' (Scanned locally; the host inspector did not answer.)' : '') + '</div>';
      h += '<div class="vs-ov-body">';
      h += section('Event hooks', 'zap', 'gold', listItems(info.events), 'No on.* hooks found.');
      h += section('Enemy definitions', 'skull', 'rust', listItems(info.enemies), 'No enemies defined.');
      h += section('Weapon definitions', 'crosshair', 'rust', listItems(info.weapons), 'No weapons defined.');
      h += section('Required kits', 'package', 'violet', listItems(info.requires), 'No require() kits.');
      h += section('Functions', 'braces', 'blue', listItems(info.functions), 'No named functions.');
      h += section('Engine API calls', 'activity', 'teal', callNames.map(function (n) { return { name: n + (uniq[n] > 1 ? '  x' + uniq[n] : ''), line: 0 }; }), 'No API calls detected.');
      h += '</div><div class="vs-ov-foot"><button type="button" class="btn st-btn small" data-ov-act="code">Open in Code</button>' +
        '<button type="button" class="btn st-btn small primary" data-ov-act="create">Create Visual Graph...</button></div>';
      host_el.innerHTML = h;
    }
    function createGraphFromOverview() {
      var o = S.overview;
      if (!o) return;
      var stem = slugify(baseName(o.relPath)) + '_visual';
      S.overview = null;
      S.mode = 'logic';
      createDoc('logic', stem, 'weapon-proc', '');
    }

    /* ---------------- compile & jump ---------------- */
    function compile() {
      var s = sess();
      if (!s) return;
      if (!s.relPath) s.relPath = S.mode === 'logic' ? '.studio/logic/' + slugify(s.doc.name) + '.graph.json' : '.studio/fsm/' + slugify(s.doc.name) + '.state.json';
      s.compiling = true;
      s.compileStarted = Date.now();
      renderToolbar();
      host.post({ cmd: 'vscriptSaveCompile', relPath: s.relPath, content: serializeDoc(S.mode, s.doc) });
      host.logOutput('Compiling ' + s.relPath + '...', '');
      var started = s.compileStarted;
      setTimeout(function () {
        if (s.compiling && s.compileStarted === started) {
          s.compiling = false;
          renderToolbar();
          hint('No compiler response from the host.', 'warn');
        }
      }, 15000);
    }
    function diagNode(d) {
      if (!d) return '';
      var id = d.node || d.node_id || d.nodeId || d.state || d.state_id || '';
      if (id) return String(id);
      var m = /\b(?:node|state)\s+['"]?([A-Za-z0-9_]+)/i.exec(String(d.message || ''));
      return m ? m[1] : '';
    }
    function onCompileResult(msg) {
      var kind = /^\.studio\/fsm\//i.test(msg.relPath || '') ? 'fsm' : 'logic';
      var s = S.cur[kind];
      if (!s || (s.relPath && s.relPath !== msg.relPath)) return false;
      s.compiling = false;
      s.errors = {};
      var diags = Array.isArray(msg.diagnostics) ? msg.diagnostics : [];
      var errs = 0, warns = 0;
      diags.forEach(function (d) {
        var sev = String(d.severity || 'info');
        if (sev === 'error') errs++; else if (sev === 'warning') warns++;
        var nid = diagNode(d);
        if (nid && (sev === 'error' || sev === 'warning')) s.errors[nid] = (d.code ? d.code + ': ' : '') + (d.message || '');
        host.logOutput('  ' + (d.code ? d.code + ' ' : '') + (d.message || '') + (nid ? ' [' + nid + ']' : ''), sev === 'error' ? 'err' : (sev === 'warning' ? 'warn' : ''));
      });
      var rep = msg.report || {};
      if (msg.ok) {
        s.dirty = false;
        s.unsaved = false;
        if (msg.sourcemap) s.sourcemap = parseMaybeJson(msg.sourcemap);
        s.outPrimaryRel = msg.outPrimaryRel || s.outPrimaryRel;
        var list = S.docs[kind];
        if (list.indexOf(s.relPath) < 0) { list.push(s.relPath); list.sort(); }
        var summary = (kind === 'logic' ? (rep.node_count || s.doc.nodes.length) + ' nodes, ' + (rep.wire_count || s.doc.wires.length) + ' wires'
          : (rep.state_count || s.doc.states.length) + ' states, ' + (rep.transition_count || s.doc.transitions.length) + ' transitions') +
          (rep.generated_lines ? ', ' + rep.generated_lines + ' lines' : '') +
          (rep.coop_sim_passed ? ', co-op sim passed' : '') + (typeof rep.elapsed_ms === 'number' ? ' in ' + rep.elapsed_ms.toFixed(1) + ' ms' : '');
        host.logOutput('Compiled ' + s.relPath + ' -> ' + (s.outPrimaryRel || s.doc.output) + ' (' + summary + ')', warns ? 'warn' : 'ok');
        host.toast('Compiled ' + (s.outPrimaryRel || s.doc.output), warns ? 'warn' : 'ok');
      } else {
        var first = diags.filter(function (d) { return d.severity === 'error'; })[0] || diags[0];
        host.logOutput('Compile failed for ' + s.relPath + (first ? ': ' + (first.message || '') : ''), 'err');
        host.toast('Compile failed' + (first ? ': ' + (first.message || '') : ''), 'err');
        host.showOutput();
      }
      if (S.mode === kind) renderAll();
      return true;
    }
    function outRel(s) { return s ? (s.outPrimaryRel || s.doc.output || '') : ''; }
    function jumpToLua(id) {
      var s = sess();
      if (!s || !id) return;
      var r = smNodeRange(s.sourcemap, id);
      if (!r) {
        var lm = S.lineMaps[outRel(s)];
        if (lm) {
          var lines = Object.keys(lm).filter(function (k) { return lm[k] === id; }).map(Number).sort(function (a, b) { return a - b; });
          if (lines.length) r = { start: lines[0], end: lines[lines.length - 1] };
        }
      }
      if (!r) {
        host.toast(s.sourcemap ? 'This node has no generated lines of its own (values inline into their consumers).' : 'Compile Lua first to map this node to code.', 'info');
        return;
      }
      host.selectCodeLines(outRel(s), r.start, r.end);
    }

    /* ---------------- DAP / cursor highlight ---------------- */
    function highlightLuaLine(relPath, line) {
      var rel = String(relPath || '').replace(/\\/g, '/');
      var ln = parseInt(line, 10) || 0;
      if (!rel || !ln) return null;
      var kinds = [S.mode, S.mode === 'logic' ? 'fsm' : 'logic'];
      for (var i = 0; i < kinds.length; i++) {
        var s = S.cur[kinds[i]];
        if (!s || outRel(s) !== rel) continue;
        var nid = smLineNode(s.sourcemap, ln);
        if (!nid && S.lineMaps[rel]) nid = S.lineMaps[rel][String(ln)] || null;
        if (!nid) continue;
        if (kinds[i] !== S.mode) { S.mode = kinds[i]; S.sel = { nodes: [], wires: [] }; S.overview = null; }
        S.dapNode = nid;
        if (S.active) { renderAll(); centerOn(nid); } else S.dirtyRender = true;
        return nid;
      }
      return null;
    }

    /* ---------------- mouse interaction ---------------- */
    function portFromEl(el) {
      var port = el && el.closest ? el.closest('.vs-port') : null;
      if (!port) return null;
      var nodeEl = port.closest('[data-node]');
      return { node: nodeEl.getAttribute('data-node'), pin: port.getAttribute('data-pin'), dir: port.getAttribute('data-dir'), type: port.getAttribute('data-type'), el: port };
    }
    function markCompat(from) {
      var ports = els.world.querySelectorAll('.vs-port');
      for (var i = 0; i < ports.length; i++) {
        var p = portFromEl(ports[i]);
        if (!p) continue;
        if (p.node === from.node && p.pin === from.pin && p.dir === from.dir) { ports[i].classList.add('origin'); continue; }
        var c = (p.dir !== from.dir) ? canConnect(from, p) : { ok: false };
        ports[i].classList.toggle('compat', !!c.ok);
        ports[i].classList.toggle('incompat', !c.ok);
      }
      els.canvas.classList.add('vs-wiring');
    }
    function clearCompat() {
      var ports = els.world.querySelectorAll('.vs-port.compat, .vs-port.incompat, .vs-port.origin, .vs-port.hover-bad');
      for (var i = 0; i < ports.length; i++) ports[i].classList.remove('compat', 'incompat', 'origin', 'hover-bad');
      els.canvas.classList.remove('vs-wiring');
    }
    function onCanvasDown(e) {
      if (!sess()) return;
      closeAddPop();
      if (els.newPop && !els.newPop.hidden) closeNewPop();
      var t = e.target;
      var isPan = e.button === 1 || (e.button === 0 && S.spaceDown);
      if (isPan) {
        e.preventDefault();
        var v0 = view();
        drag = { type: 'pan', x0: e.clientX, y0: e.clientY, panX: v0.panX, panY: v0.panY };
        els.canvas.classList.add('vs-panning');
        return;
      }
      if (e.button !== 0) return;
      if (t.closest('input, textarea, select')) return;
      var w = toWorld(e.clientX, e.clientY);
      if (S.mode === 'logic') {
        var port = portFromEl(t);
        if (port) {
          e.preventDefault();
          var from = port;
          if (port.dir === 'in') {
            var s = S.cur.logic, existing = null;
            s.doc.wires.forEach(function (x) { if (x.to.node === port.node && x.to.pin === port.pin) existing = x; });
            if (existing && port.type !== 'exec') {
              checkpoint();
              s.doc.wires = s.doc.wires.filter(function (x) { return x !== existing; });
              var srcNode = findNode(existing.from.node);
              renderAll();
              from = { node: existing.from.node, pin: existing.from.pin, dir: 'out', type: pinType(srcNode, existing.from.pin, 'out') };
              drag = { type: 'wire', from: from, detached: true };
              markCompat(from);
              updateTempWire(w.x, w.y);
              return;
            }
          }
          drag = { type: 'wire', from: from, detached: false };
          markCompat(from);
          updateTempWire(w.x, w.y);
          return;
        }
      } else {
        var outH = t.closest('[data-state-out]');
        if (outH) {
          e.preventDefault();
          drag = { type: 'trans', from: outH.getAttribute('data-state-out') };
          els.canvas.classList.add('vs-wiring');
          updateTempWire(w.x, w.y);
          return;
        }
      }
      var wireEl = t.closest('[data-wire]');
      if (wireEl) {
        var wid = wireEl.getAttribute('data-wire');
        if (e.shiftKey || e.ctrlKey) {
          var ws = S.sel.wires.slice(), wi = ws.indexOf(wid);
          if (wi >= 0) ws.splice(wi, 1); else ws.push(wid);
          setSelection(S.sel.nodes, ws);
        } else setSelection([], [wid]);
        els.canvas.focus();
        return;
      }
      var itemEl = t.closest('[data-node],[data-state]');
      if (itemEl) {
        var id = itemEl.getAttribute('data-node') || itemEl.getAttribute('data-state');
        if (e.shiftKey || e.ctrlKey) {
          var ns = S.sel.nodes.slice(), ni = ns.indexOf(id);
          if (ni >= 0) ns.splice(ni, 1); else ns.push(id);
          setSelection(ns, S.sel.wires);
        } else if (S.sel.nodes.indexOf(id) < 0) {
          setSelection([id], []);
        } else {
          pushInspector();
          renderStrip();
        }
        var starts = {};
        S.sel.nodes.forEach(function (sid) {
          var o = S.mode === 'logic' ? findNode(sid) : findState(sid);
          if (o) starts[sid] = { x: o.x, y: o.y };
        });
        drag = { type: 'move', x0: w.x, y0: w.y, starts: starts, primary: id, moved: false, snapshot: JSON.stringify(sess().doc) };
        els.canvas.focus();
        return;
      }
      drag = { type: 'marquee', x0: w.cx, y0: w.cy, additive: e.shiftKey || e.ctrlKey, base: S.sel.nodes.slice() };
      els.marquee.hidden = true;
      els.canvas.focus();
    }
    function updateTempWire(wx, wy) {
      var p = els.world.querySelector('#vsTempWire');
      if (!p) return;
      var a;
      if (drag.type === 'wire') {
        var n = findNode(drag.from.node);
        a = pinPos(n, drag.from.pin, drag.from.dir);
        var d = drag.from.dir === 'out' ? wirePath(a.x, a.y, wx, wy) : wirePath(wx, wy, a.x, a.y);
        p.setAttribute('d', d);
        p.setAttribute('class', 'vs-wire vs-wire-temp vs-t-' + drag.from.type + (drag.from.type === 'exec' ? ' vs-wire-exec' : ''));
      } else if (drag.type === 'trans') {
        var st = findState(drag.from);
        var g = stateGeom(st);
        p.setAttribute('d', wirePath(st.x + g.w, st.y + g.h / 2, wx, wy));
        p.setAttribute('class', 'vs-wire vs-wire-temp vs-trans');
      }
    }
    function onDocMove(e) {
      if (!drag) return;
      if (drag.type === 'pan') {
        var v = view();
        v.panX = drag.panX + (e.clientX - drag.x0);
        v.panY = drag.panY + (e.clientY - drag.y0);
        applyView();
        return;
      }
      var w = toWorld(e.clientX, e.clientY);
      if (drag.type === 'move') {
        var dx = w.x - drag.x0, dy = w.y - drag.y0;
        if (!drag.moved && Math.abs(dx) < 3 && Math.abs(dy) < 3) return;
        drag.moved = true;
        var p0 = drag.starts[drag.primary];
        var ox = snap(p0.x + dx) - p0.x, oy = snap(p0.y + dy) - p0.y;
        Object.keys(drag.starts).forEach(function (id) {
          var o = S.mode === 'logic' ? findNode(id) : findState(id);
          if (!o) return;
          o.x = drag.starts[id].x + ox;
          o.y = drag.starts[id].y + oy;
          var el = els.world.querySelector(S.mode === 'logic' ? '[data-node="' + cssEsc(id) + '"]' : '[data-state="' + cssEsc(id) + '"]');
          if (el) { el.style.left = o.x + 'px'; el.style.top = o.y + 'px'; }
        });
        renderWiresOnly();
        return;
      }
      if (drag.type === 'wire' || drag.type === 'trans') {
        updateTempWire(w.x, w.y);
        if (drag.type === 'wire') {
          var over = portFromEl(document.elementFromPoint(e.clientX, e.clientY));
          var bad = els.world.querySelectorAll('.vs-port.hover-bad');
          for (var i = 0; i < bad.length; i++) bad[i].classList.remove('hover-bad');
          if (over && !(over.node === drag.from.node && over.pin === drag.from.pin)) {
            var c = canConnect(drag.from, over);
            if (!c.ok && c.reason) { over.el.classList.add('hover-bad'); hint(c.reason, 'warn'); }
            else if (c.ok) hint('', '');
          }
        }
        return;
      }
      if (drag.type === 'marquee') {
        var x0 = Math.min(drag.x0, w.cx), y0 = Math.min(drag.y0, w.cy);
        var x1 = Math.max(drag.x0, w.cx), y1 = Math.max(drag.y0, w.cy);
        if (x1 - x0 < 3 && y1 - y0 < 3) return;
        drag.active = true;
        var m = els.marquee;
        m.hidden = false;
        m.style.left = x0 + 'px'; m.style.top = y0 + 'px'; m.style.width = (x1 - x0) + 'px'; m.style.height = (y1 - y0) + 'px';
        var v2 = view();
        var bx0 = (x0 - v2.panX) / v2.zoom, by0 = (y0 - v2.panY) / v2.zoom, bx1 = (x1 - v2.panX) / v2.zoom, by1 = (y1 - v2.panY) / v2.zoom;
        var hits = drag.base.slice();
        itemRects().forEach(function (r) {
          if (r.x < bx1 && r.x + r.w > bx0 && r.y < by1 && r.y + r.h > by0 && hits.indexOf(r.id) < 0) hits.push(r.id);
        });
        S.sel.nodes = drag.additive ? hits : hits.filter(function (id) { return drag.base.indexOf(id) < 0 || true; });
        if (!drag.additive) {
          S.sel.nodes = [];
          itemRects().forEach(function (r) { if (r.x < bx1 && r.x + r.w > bx0 && r.y < by1 && r.y + r.h > by0) S.sel.nodes.push(r.id); });
        }
        S.sel.wires = [];
        paintSelection();
      }
    }
    function cssEsc(s) { return String(s).replace(/["\\]/g, '\\$&'); }
    function onDocUp(e) {
      if (!drag) return;
      var d = drag;
      drag = null;
      if (d.type === 'pan') { els.canvas.classList.remove('vs-panning'); return; }
      if (d.type === 'move') {
        if (d.moved) {
          var s = sess();
          s.undo.push(d.snapshot);
          if (s.undo.length > HISTORY_LIMIT) s.undo.shift();
          s.redo = [];
          markDirty();
          if (S.mode === 'fsm') renderAll();
        }
        return;
      }
      if (d.type === 'marquee') {
        els.marquee.hidden = true;
        if (!d.active && !d.additive) setSelection([], []);
        else { renderStrip(); pushInspector(); }
        return;
      }
      if (d.type === 'wire') {
        var target = portFromEl(document.elementFromPoint(e.clientX, e.clientY));
        clearCompat();
        var tmp = els.world.querySelector('#vsTempWire');
        if (tmp) tmp.setAttribute('d', '');
        if (target && !(target.node === d.from.node && target.pin === d.from.pin)) {
          var c = canConnect(d.from, target);
          if (c.ok) {
            if (d.detached) { var ss = sess(); ss.undo.pop(); }
            addWire(c.out, c.inn);
            renderAll();
            hint('', '');
          } else {
            if (d.detached) markDirty();
            renderAll();
            if (c.reason) hint(c.reason, 'warn');
          }
          return;
        }
        var overCanvas = e.target && els.canvas.contains(e.target) && !e.target.closest('[data-node]');
        if (d.detached) markDirty();
        renderAll();
        if (overCanvas) {
          var w = toWorld(e.clientX, e.clientY);
          openAddPop(d.from.dir === 'out' ? w.x + 20 : w.x - 240, w.y - 30, d.from, { x: e.clientX, y: e.clientY });
        }
        return;
      }
      if (d.type === 'trans') {
        els.canvas.classList.remove('vs-wiring');
        var tmp2 = els.world.querySelector('#vsTempWire');
        if (tmp2) tmp2.setAttribute('d', '');
        var el = document.elementFromPoint(e.clientX, e.clientY);
        var stEl = el && el.closest ? el.closest('[data-state]') : null;
        if (stEl) {
          var to = stEl.getAttribute('data-state');
          if (to && to !== d.from) {
            var sf = S.cur.fsm;
            checkpoint();
            var pri = 1;
            sf.doc.transitions.forEach(function (t) { if (t.from === d.from) pri = Math.max(pri, (Number(t.priority) || 0) + 1); });
            var tid = nextId('t', sf.doc.transitions);
            sf.doc.transitions.push({ id: tid, from: d.from, to: to, priority: pri, condition: { type: 'timer_ms', value: 1000 } });
            markDirty();
            renderAll();
            setSelection([], [tid]);
            return;
          }
        }
        renderAll();
      }
    }
    function onWheel(e) {
      if (!sess()) return;
      e.preventDefault();
      var w = toWorld(e.clientX, e.clientY);
      zoomAt(e.deltaY > 0 ? 1 / 1.12 : 1.12, w.cx, w.cy);
    }
    function onDblClick(e) {
      var t = e.target;
      if (t.closest('input, textarea')) return;
      var itemEl = t.closest('[data-node],[data-state]');
      if (itemEl) { jumpToLua(itemEl.getAttribute('data-node') || itemEl.getAttribute('data-state')); return; }
      if (!t.closest('[data-wire]')) {
        var w = toWorld(e.clientX, e.clientY);
        openAddPop(w.x, w.y, null, { x: e.clientX, y: e.clientY });
      }
    }
    function onCanvasKey(e) {
      var tag = (e.target && e.target.tagName || '').toLowerCase();
      var inField = tag === 'input' || tag === 'textarea' || tag === 'select';
      var ctrl = e.ctrlKey || e.metaKey;
      var key = (e.key || '').toLowerCase();
      if (e.key === ' ' && !inField) { S.spaceDown = true; els.canvas.classList.add('vs-space'); e.preventDefault(); return; }
      if (inField) return;
      if ((e.key === 'Delete' || e.key === 'Backspace') && !ctrl) {
        if (deleteSelection()) { e.preventDefault(); e.stopPropagation(); }
        return;
      }
      if (ctrl && key === 'z' && !e.shiftKey) { e.preventDefault(); e.stopPropagation(); if (!undo()) hint('Nothing to undo in this graph.', ''); return; }
      if (ctrl && (key === 'y' || (key === 'z' && e.shiftKey))) { e.preventDefault(); e.stopPropagation(); if (!redo()) hint('Nothing to redo in this graph.', ''); return; }
      if (ctrl && key === 'a') {
        e.preventDefault(); e.stopPropagation();
        setSelection(itemRects().map(function (r) { return r.id; }), []);
        return;
      }
      if (!ctrl && key === 'f') { e.preventDefault(); fitView(); return; }
      if (!ctrl && key === 'a' && e.shiftKey) { e.preventDefault(); openAddPop(); return; }
      if (e.key === 'Escape') { closeAddPop(); setSelection([], []); return; }
    }
    function onCanvasKeyUp(e) {
      if (e.key === ' ') { S.spaceDown = false; els.canvas.classList.remove('vs-space'); }
    }
    function onWorldInput(e) {
      var t = e.target;
      var nodeEl = t.closest('[data-node]');
      if (!nodeEl) return;
      var n = findNode(nodeEl.getAttribute('data-node'));
      if (!n) return;
      if (t.hasAttribute('data-lua-code')) {
        if (!t._ck) { checkpoint(); t._ck = true; }
        n.params.code = t.value;
        markDirty();
        return;
      }
      var pid = t.getAttribute('data-lit');
      if (!pid) return;
      if (!t._ck) { checkpoint(); t._ck = true; }
      var pt = pinType(n, pid, 'in');
      n.params[pid] = t.type === 'checkbox' ? !!t.checked : coerce(t.value, pt);
      markDirty();
      if (t.type === 'checkbox') { t._ck = false; pushInspector(); }
    }
    function onWorldChange(e) {
      var t = e.target;
      if (t._ck) { t._ck = false; pushInspector(); }
    }

    /* ---------------- host messages ---------------- */
    function onDocLoaded(msg) {
      var kind = msg.docKind === 'fsm' ? 'fsm' : (msg.docKind === 'logic' ? 'logic' : '');
      if (!kind) return false;
      var pend = S.pendingInit;
      if (!msg.ok) {
        if (pend && pend.kind === kind) { clearTimeout(pend.timer); fallbackInit(msg.error ? String(msg.error) + '.' : 'The host could not scaffold the document.'); }
        else host.toast(msg.error || ('Could not open ' + (msg.relPath || 'document')), 'err');
        return true;
      }
      var doc = parseMaybeJson(msg.doc);
      if (!doc) { host.toast('Document is not valid JSON: ' + (msg.relPath || ''), 'err'); return true; }
      if (pend && pend.kind === kind) { clearTimeout(pend.timer); S.pendingInit = null; }
      var rel = String(msg.relPath || '').replace(/\\/g, '/');
      var prior = S.cur[kind];
      if (prior && prior.relPath === rel && prior.dirty && !prior.unsaved) {
        host.toast('Kept your unsaved edits to ' + rel + '.', 'warn');
        return true;
      }
      S.overview = null;
      S.overviewRequest = '';
      S.mode = kind;
      var sObj = makeSession(kind, doc, rel, msg.sourcemap, false);
      if (msg.outPrimaryRel) sObj.outPrimaryRel = msg.outPrimaryRel;
      var list = S.docs[kind];
      if (rel && list.indexOf(rel) < 0) { list.push(rel); list.sort(); }
      S.sel = { nodes: [], wires: [] };
      S.dapNode = '';
      var hadView = !!S.views[viewKey()];
      renderAll();
      if (!hadView) fitView();
      pushInspector();
      host.logOutput('Opened ' + rel, '');
      return true;
    }
    function onHostMessage(msg) {
      if (!msg || !msg.kind) return false;
      if (msg.kind === 'vscriptCatalogResult') {
        setCatalog(msg.catalog);
        if (S.active) renderAll();
        return true;
      }
      if (msg.kind === 'vscriptDocsList') {
        S.docs.logic = (msg.logic || []).map(String).sort();
        S.docs.fsm = (msg.fsm || []).map(String).sort();
        ['logic', 'fsm'].forEach(function (k) {
          var s = S.cur[k];
          if (s && s.relPath && !s.unsaved && S.docs[k].indexOf(s.relPath) < 0) S.docs[k].push(s.relPath);
        });
        if (!S.cur.logic && !S.cur.fsm && !S.overview && S.docs.logic.length && !S.autoOpened) {
          S.autoOpened = true;
          host.post({ cmd: 'vscriptLoadDoc', relPath: S.docs.logic[0] });
        }
        renderDocSelect();
        return false;
      }
      if (msg.kind === 'vscriptDocLoaded') return onDocLoaded(msg);
      if (msg.kind === 'vscriptCompileResult') {
        if (/^\.studio\/timelines\//i.test(msg.relPath || '')) return false;
        return onCompileResult(msg);
      }
      if (msg.kind === 'vscriptInspectResult') {
        var rel = String(msg.relPath || '').replace(/\\/g, '/');
        var info = parseMaybeJson(msg.info) || {};
        if (info.node_line_map) S.lineMaps[rel] = info.node_line_map;
        if (rel === S.overviewRequest) applyInspect(rel, info, false);
        return true;
      }
      return false;
    }

    /* ---------------- lifecycle ---------------- */
    function ensureStarter() {
      if (S.cur[S.mode]) return;
      if (S.mode === 'logic') makeSession('logic', localLogicTemplate('weapon-proc', 'weapon_proc'), '', null, true);
      else makeSession('fsm', localFsmTemplate('enemy-boss', 'boss_brain'), '', null, true);
      S.needsFit = true;
    }
    function activate() {
      S.active = true;
      if (!S.catalog) setCatalog(null);
      if (!S.catalogRequested) {
        S.catalogRequested = true;
        host.post({ cmd: 'vscriptCatalog', query: '', module: '', realm: '' });
      }
      if (!S.docsRequested) {
        S.docsRequested = true;
        host.post({ cmd: 'vscriptListDocs' });
      }
      var open = host.getOpenRelPath();
      if (/^scripts\/.+\.lua$/i.test(open || '') && open !== S.lastInspected) {
        var matched = ['logic', 'fsm'].filter(function (k) { return S.cur[k] && outRel(S.cur[k]) === open; })[0];
        S.lastInspected = open;
        if (matched) { S.mode = matched; S.overview = null; }
        else requestInspect(open);
      }
      ensureStarter();
      renderAll();
      if (S.needsFit || S.dirtyRender) { S.dirtyRender = false; fitView(); }
      if (S.dapNode) centerOn(S.dapNode);
      pushInspector();
    }
    function deactivate() {
      S.active = false;
      closeAddPop();
      if (els.newPop) els.newPop.hidden = true;
    }
    function setMode(mode) {
      var m = mode === 'fsm' ? 'fsm' : 'logic';
      if (m === S.mode && !(m === 'logic' && S.overview)) { renderAll(); return; }
      S.mode = m;
      if (m === 'fsm') S.overview = null;
      S.sel = { nodes: [], wires: [] };
      S.dapNode = '';
      closeAddPop();
      if (!S.cur[m]) {
        var list = S.docs[m];
        if (list.length) host.post({ cmd: 'vscriptLoadDoc', relPath: list[0] });
        ensureStarter();
      }
      renderAll();
      if (!S.views[viewKey()] || S.needsFit) fitView();
      if (host.onModeChanged) host.onModeChanged(S.mode);
      pushInspector();
    }
    function onProjectOpened() {
      S.docs = { logic: [], fsm: [] };
      S.cur = { logic: null, fsm: null };
      S.views = {};
      S.overview = null;
      S.overviewRequest = '';
      S.lastInspected = '';
      S.lineMaps = {};
      S.autoOpened = false;
      S.sel = { nodes: [], wires: [] };
      S.docsRequested = false;
      if (S.active) activate();
    }
    function onLuaOpened(rel) {
      S.openLua = rel;
      if (S.active && rel !== S.lastInspected) activate();
    }

    function mount() {
      els.root = $('paneLogic');
      els.canvas = $('vsCanvas');
      els.world = $('vsWorld');
      els.marquee = $('vsMarquee');
      els.hint = $('vsHint');
      els.overview = $('vsOverview');
      els.strip = $('vsStrip');
      els.docSelect = $('vsDocSelect');
      els.modeLogic = $('vsModeLogic');
      els.modeFsm = $('vsModeFsm');
      els.add = $('vsBtnAdd');
      els.addLabel = $('vsBtnAddLabel');
      els.addPop = $('vsAddPop');
      els.layout = $('vsBtnLayout');
      els.fit = $('vsBtnFit');
      els.zoomText = $('vsZoomText');
      els.compile = $('vsBtnCompile');
      els.newPop = $('vsNewPop');
      if (!els.root || !els.canvas) return;

      els.addPop.innerHTML =
        '<div class="vs-add-search"><div class="search-field">' + icon('search') +
        '<input type="text" id="vsAddSearch" placeholder="Search nodes by name, domain, or realm..." spellcheck="false" autocomplete="off" aria-label="Search nodes"></div></div>' +
        '<div class="vs-add-filters"><select id="vsAddCat" class="df-tool-select" aria-label="Category"><option value="">All categories</option>' +
        CATEGORIES.map(function (c) { return '<option value="' + c.id + '">' + esc(c.name) + '</option>'; }).join('') + '</select>' +
        '<select id="vsAddRealm" class="df-tool-select" aria-label="Realm"><option value="">Any realm</option><option value="server">Server</option><option value="client">Client</option><option value="shared">Shared</option></select>' +
        '<span class="vs-add-count" id="vsAddCount"></span></div>' +
        '<div class="vs-add-list" id="vsAddList" role="listbox"></div>';
      els.addSearch = $('vsAddSearch');
      els.addCat = $('vsAddCat');
      els.addRealm = $('vsAddRealm');
      els.addList = $('vsAddList');
      els.addCount = $('vsAddCount');

      els.newPop.innerHTML =
        '<div class="vs-new-title" id="vsNewTitle">New Logic Graph</div>' +
        '<label class="vs-new-row"><span>Name</span><input type="text" id="vsNewName" class="mono" spellcheck="false" aria-label="Document name"></label>' +
        '<label class="vs-new-row"><span>Starter</span><select id="vsNewTemplate" aria-label="Starter template"></select></label>' +
        '<div class="vs-new-foot"><button type="button" class="btn st-btn small" id="vsNewCancel">Cancel</button>' +
        '<button type="button" class="btn st-btn small primary" id="vsNewCreate">Create</button></div>';
      els.newTitle = $('vsNewTitle');
      els.newName = $('vsNewName');
      els.newTemplate = $('vsNewTemplate');

      els.canvas.addEventListener('mousedown', onCanvasDown);
      els.canvas.addEventListener('dblclick', onDblClick);
      els.canvas.addEventListener('wheel', onWheel, { passive: false });
      els.canvas.addEventListener('keydown', onCanvasKey);
      els.canvas.addEventListener('keyup', onCanvasKeyUp);
      els.canvas.addEventListener('blur', function () { S.spaceDown = false; els.canvas.classList.remove('vs-space'); });
      els.world.addEventListener('input', onWorldInput);
      els.world.addEventListener('change', onWorldChange);
      els.world.addEventListener('keydown', function (e) {
        var tag = (e.target.tagName || '').toLowerCase();
        if ((tag === 'input' || tag === 'textarea') && (e.key === 'Delete' || e.key === 'Backspace' || e.key === ' ')) e.stopPropagation();
        if (tag === 'input' && e.key === 'Enter') { e.preventDefault(); e.target.blur(); }
      });
      document.addEventListener('mousemove', onDocMove);
      document.addEventListener('mouseup', onDocUp);
      els.world.addEventListener('click', function (e) {
        var lbl = e.target.closest('.vs-trans-label');
        if (lbl) { setSelection([], [lbl.getAttribute('data-wire')]); els.canvas.focus(); }
      });

      els.modeLogic.addEventListener('click', function () { setMode('logic'); });
      els.modeFsm.addEventListener('click', function () { setMode('fsm'); });
      els.add.addEventListener('click', function (e) {
        e.stopPropagation();
        if (els.addPop.hidden) openAddPop(); else closeAddPop();
      });
      els.layout.addEventListener('click', function () {
        if (!sess()) return;
        checkpoint();
        autoLayout(S.mode);
        markDirty();
        renderAll();
        fitView();
      });
      els.fit.addEventListener('click', fitView);
      els.zoomText.addEventListener('click', function () {
        var c = els.canvas;
        zoomAt(1 / view().zoom, (c.clientWidth || 400) / 2, (c.clientHeight || 300) / 2);
      });
      els.compile.addEventListener('click', compile);
      els.docSelect.addEventListener('change', function () {
        var v = els.docSelect.value;
        if (v === '__new__') { openNewPop(); return; }
        if (v === '__overview__' || v === '__untitled__') return;
        var cur = sess();
        if (cur && cur.relPath === v && !S.overview) return;
        var kind = S.docs.fsm.indexOf(v) >= 0 ? 'fsm' : 'logic';
        if (S.cur[kind] && S.cur[kind].relPath === v) { S.overview = null; S.mode = kind; S.sel = { nodes: [], wires: [] }; renderAll(); pushInspector(); return; }
        host.post({ cmd: 'vscriptLoadDoc', relPath: v });
      });

      els.addSearch.addEventListener('input', renderAddList);
      els.addCat.addEventListener('change', renderAddList);
      els.addRealm.addEventListener('change', renderAddList);
      els.addSearch.addEventListener('keydown', function (e) {
        var n = S.addPop.items.length;
        if (e.key === 'ArrowDown') { e.preventDefault(); if (n) { S.addPop.sel = (S.addPop.sel + 1) % n; syncAddSel(); } }
        else if (e.key === 'ArrowUp') { e.preventDefault(); if (n) { S.addPop.sel = (S.addPop.sel - 1 + n) % n; syncAddSel(); } }
        else if (e.key === 'Enter') { e.preventDefault(); chooseAdd(S.addPop.sel); }
        else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeAddPop(); els.canvas.focus(); }
      });
      els.addList.addEventListener('mousedown', function (e) { e.preventDefault(); });
      els.addList.addEventListener('click', function (e) {
        var b = e.target.closest('[data-add-idx]');
        if (b) chooseAdd(parseInt(b.getAttribute('data-add-idx'), 10));
      });
      els.addPop.addEventListener('mousedown', function (e) { e.stopPropagation(); });
      els.newPop.addEventListener('mousedown', function (e) { e.stopPropagation(); });
      document.addEventListener('mousedown', function (e) {
        if (!els.addPop.hidden && !els.addPop.contains(e.target) && e.target !== els.add && !els.add.contains(e.target)) closeAddPop();
        if (!els.newPop.hidden && !els.newPop.contains(e.target) && e.target !== els.docSelect) closeNewPop();
      });
      $('vsNewCancel').addEventListener('click', closeNewPop);
      $('vsNewCreate').addEventListener('click', function () {
        var name = els.newName.value.trim();
        if (!name) { els.newName.focus(); return; }
        var tpl = els.newTemplate.value;
        els.newPop.hidden = true;
        S.overview = null;
        createDoc(S.mode, name, tpl, '');
      });
      els.newName.addEventListener('keydown', function (e) {
        if (e.key === 'Enter') { e.preventDefault(); $('vsNewCreate').click(); }
        else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeNewPop(); }
      });

      els.strip.addEventListener('click', function (e) {
        var b = e.target.closest('[data-vs-act]');
        if (!b) return;
        var act = b.getAttribute('data-vs-act');
        if (act === 'props') { pushInspector(); host.showSubTab('properties'); }
        else if (act === 'jump' && S.sel.nodes.length === 1) jumpToLua(S.sel.nodes[0]);
      });
      els.overview.addEventListener('click', function (e) {
        var b = e.target.closest('[data-ov-act]');
        if (b) {
          var act = b.getAttribute('data-ov-act');
          if (act === 'create') createGraphFromOverview();
          else if (act === 'code' && S.overview) host.selectCodeLines(S.overview.relPath, 1, 1);
          return;
        }
        var row = e.target.closest('[data-ov-line]');
        if (row && S.overview) {
          var ln = parseInt(row.getAttribute('data-ov-line'), 10);
          if (ln > 0) host.selectCodeLines(S.overview.relPath, ln, ln);
        }
      });

      if (typeof ResizeObserver !== 'undefined') {
        new ResizeObserver(function () { if (S.needsFit && S.active) fitView(); }).observe(els.canvas);
      }
      setCatalog(null);
      applyView();
    }

    function getStats() {
      var s = sess();
      var ports = els.world ? els.world.querySelectorAll('.vs-port').length : 0;
      return {
        mode: S.mode,
        nodes: s && S.mode === 'logic' ? s.doc.nodes.length : 0,
        wires: s && S.mode === 'logic' ? s.doc.wires.length : 0,
        states: s && S.mode === 'fsm' ? s.doc.states.length : 0,
        transitions: s && S.mode === 'fsm' ? s.doc.transitions.length : 0,
        renderedItems: els.world ? els.world.querySelectorAll('[data-node],[data-state]').length : 0,
        renderedWires: els.world ? els.world.querySelectorAll('.vs-wire-g').length : 0,
        ports: ports,
        catalogNodes: S.catList.length,
        fallbackCatalog: S.catalogFallback,
        overview: !!S.overview,
        zoom: view().zoom
      };
    }

    mount();

    return {
      activate: activate,
      deactivate: deactivate,
      onHostMessage: onHostMessage,
      onProjectOpened: onProjectOpened,
      onLuaOpened: onLuaOpened,
      highlightLuaLine: highlightLuaLine,
      setMode: setMode,
      undo: function () { return S.active ? undo() : false; },
      redo: function () { return S.active ? redo() : false; },
      fit: fitView,
      autoLayout: function () { if (sess()) { checkpoint(); autoLayout(S.mode); markDirty(); renderAll(); fitView(); } },
      openAddNode: function () { openAddPop(); },
      addNode: function (type, x, y) { return addNodeAt(type, x || 0, y || 0, null); },
      canConnect: function (a, b) { return canConnect(a, b); },
      connect: function (a, b) { var c = canConnect(a, b); if (c.ok) { addWire(c.out, c.inn); renderAll(); } return c; },
      selectItems: function (ids) { setSelection(ids || [], []); },
      deleteSelection: deleteSelection,
      compile: compile,
      getStats: getStats,
      getDoc: function () { var s = sess(); return s ? clone(s.doc) : null; },
      isActive: function () { return S.active; }
    };
  }

  return {
    create: create,
    fallbackCatalog: fallbackCatalog,
    typeCompatible: typeCompatible,
    wirePath: wirePath,
    parseActions: parseActions,
    formatActions: formatActions,
    smLineNode: smLineNode,
    smNodeRange: smNodeRange,
    localLogicTemplate: localLogicTemplate,
    localFsmTemplate: localFsmTemplate,
    PIN_TYPES: PIN_TYPES
  };
})();
