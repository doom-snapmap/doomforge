# The doomforge workbench and its SDKs

The workbench ports a thing from one game into DOOM 2016 as a Snapmap+ mod. It knows nothing about
any one demon. Its interface is three ideas, in `doomforge/core/` (package, kinds, sources, and the check):

| Idea | Where | What it is |
| --- | --- | --- |
| Package | `core/package.py`, `demons/<id>/package.json` | one port, as data: its kind, its source game, and what each facet is made of |
| Kind | `core/kinds.py` | the facets a kind has and every surface of DOOM 2016 it must meet |
| Source game | `core/sources.py`, an adapter's `source.py` (`eternal/source.py`) | how a game's files are found and read; a second game is one adapter |

```
python -m doomforge check tyrant              what is covered, what is open, what is claimed and not so
python -m doomforge check arachnotron         reads the demon's FSM from the source game and lists the classes to write
python -m doomforge surfaces enemy            the checklist: who answers each surface and how far it is proven
```

## A package

```json
{
  "schema": "doomforge.package.v1",
  "kind": "enemy",
  "id": "arachnotron",
  "name": "Arachnotron",
  "source": { "game": "doom-eternal", "entity": "ai/heavy/arachnotron" },
  "target": { "game": "doom-2016" },
  "facets": {
    "motion": { "status": "open", "provider": "animlayer", "locomotion": ["ground", "perch"], "perch": { ... } },
    "mind":   { "status": "open", "provider": "enemy-sdk", "graph": "aifsmmanager/states/aitypes/arachnotroncombat.decl" }
  }
}
```

`status` is the porter's claim (`ported`, `partial`, `open`); the check verifies what it can (files
exist, the source game and locomotion modes are known, a `ported` brain names no unwritten class)
and reports the rest as stated. `provider` names the code that does the facet.

## The Enemy kind

Facets: identity, body, motion, voice, combat, reactions, mind, editor.

Surfaces (`SURFACES` in `core/kinds.py`, 54 today): the Toybox row, every property of
`demons/demon_base`, the placed demon's SnapMap inputs and outputs, the other logic that meets
demons, the engine's AI, combat, reactions, look and sound. Each says who answers it:

- **engine**: DOOM 2016 itself, because a ported demon's Toybox row inherits `demons/demon_base`
  and so spawns as an `idPlaceableSnapAIEncounter` through the stock encounter path (health and
  damage modifiers, stagger, glory-kill-only, team, Hide/Show/Remove, On Killed and the rest).
- **emit**: the emit pipeline (models, textures on the mod's own board, animation, gore, sounds,
  decls, the Toybox row).
- **lua**: the SDK's script library, on the product's script API.
- **brain**: the demon's converted FSM.

and how far it is proven: `live`, `offline`, `stated` (follows from the engine's code as read),
`partial`, `open`. Nothing is called done that was not seen.

## The script library

What ships in the mod's `scripts\lib\` (`eternal/rules/brain/scripts.py` `ETERNAL`, from `doomforge/eternal/lua/`):

| File | What it is |
| --- | --- |
| `units.lua` | the Eternal metre in 2016 units (generated from `doom2016/units.py`) |
| `fsm.lua` | evaluates a converted Eternal `aifsmmanager` graph |
| `eternal_classes.lua` | Eternal's FSM classes; shared by every demon |
| `eternal_predict.lua` | where a target will be, as Eternal's AI predicts it |
| `eternal_attacks.lua` | the attack mechanics every Eternal demon shares |
| `adapter_product.lua` | every engine call, on the product's script API |
| `enemy_brain.lua` | one machine per demon; routes spawn, think, damage, pain, death, projectile, frame events |
| `eternal_sync.lua` | what Eternal's sync kills do to a body of the demon |

What the product ships (`snapmap-plus` `src/sdk/lua/`, required by name, never carried in the mod):

| File | What it is |
| --- | --- |
| `enemy_snapmap.lua` | SnapMap's rules: the editor's Spawn Behavior and role, Follow orders, a teleport, and 2016's enemy when the demon holds none |
| `enemy_target.lua` | who a demon fights: DOOM 2016's `Shared_SocialRelationAvailable` on the engine's relations (`ai:relations`) |
| `enemy_locomotion.lua` | locomotion modes: `ground`, `perch` (walls and ceilings); a new mode is one provider |
| `enemy.lua` | `bind(entityDef, brain)`, per-generation state, body arbitration, helper ownership and retirement |
| `enemy_status.lua` | native pain, sync and timed interrupts, stagger policy and tendril stun |
| `enemy_phase.lua` | phase progression and sync participant lifetime |
| `enemy_archetype.lua` | shared controllers for actors without a source FSM |
| `combat.lua` | damage attribution, melee queries and shared damage predicates |
| `enemy_weapon.lua` | how a demon holds and fires its weapon, on the engine's fire control |
| `enemy_probe.lua` | measures what a brain does, as lines in the mod's script log |
| `enemy_placement.lua` | the older name of `enemy_snapmap.lua` |

A demon is a spec and a three-line entry script, its own data under `doomforge/demons/<demon>/lua/` (the Tyrant's: `tyrant_brain.lua`, `mod/tyrant.lua`); the spec names its converted modules and hands its own facts to the adapter (`adapter`) and the class library (`class_config`). The attack mechanics every Eternal demon shares are `eternal_attacks.lua`.

### Ownership and summons

The server binds each definition once. Register supplemental setup with
`require("enemy").on_spawn(def, fn)` so an actor selected by behavior receives it too.
The SDK suspends the brain before a native path, pain, sync or scripted interrupt.
Suspension and release to native search exit the current FSM, cancel queued pulls and
animation requests, and turn off beams. A map tick advances already launched waves,
markers and rockets on frames without a combat step, including after death. Removal
disposes of their remaining effects.

Use `require("enemy_brain").bind_helper(def, spec)` once for a summoned SDK controller.
An Eternal spec bound through the ordinary entry can also set `helper = true`. Pass
`phases` and `on_phase` through the spec when its data defines phase steps.
`A.summon(owner, def, tag, bound, target, use_tag_axis)` returns the child or nil and
a reason. The engine supplies its team and faction. The SDK seeds pursuit of a hostile
target (defaulting to the owner's enemy) and retires descendants on death or removal.
The optional joint binding only controls physical attachment. Call
`child:release_summon()` to detach while retaining ownership, or
`A.release_summon(owner, child, bound)` to launch an independent actor. Pass the
current attachment state. A busy sync or failed detach keeps the child owned.

The host needs the product's `entity:stop_gore_fx()` method for sync cuts.
The original body's gore manager can still be playing wound sprays when the
replacement body takes over. A helper's `stopAllGoreFXForStuntDouble` cue stops
those sprays through its sync partner. An actor's `gore_fx_stop` cue has a
separate binding because the combat frame handler is suspended during a sync.
Neither cue stops the render parameter that fades the body.

### Fire, aim and turning

The engine fires, aims and turns the demon; the layer orders it and keeps no copy of it.

- **Fire.** `adapter_product.lua` sits on `enemy_weapon`. `fire_mode` sets the engine's mode, and in a
  firing mode (`FIREWHENREADY`, `SPRAYWHENREADY`) the engine's fire control asks its gate each frame,
  pulls the trigger when it passes, holds it for a burst drawn from the weapon decl's `skillSettings`,
  releases it, waits the repull interval and launches each shot at the weapon's `firingInterval`. The
  gate needs an aim focus on a target the demon is aware of, the aim tracker caught up with it, the
  target in the weapon's range and the muzzle test (a ray from the `muzzlereference` tag through a
  sphere at the focus point). `trigger` is the engine's pull or release; `trigger_pulled` and
  `weapon_ready` read its state. A clip's own `ae_aIPullTrigger` and `ae_equipInventoryItem` rows act by
  themselves. The layer launches no projectile.
- **Aim.** The aim focus is the demon's enemy: set by every state that focuses, by `set_enemy`, and by
  the think (`fire_tick`, which only re-points the focus when the enemy changes). A position
  (`aim_point`) is a fixed focus until an entity replaces it. Without a valid focus the gate never
  passes. The engine's aim tracker (the demon's emitted `fkGraph` and `trackingParmsList` entry) turns
  the barrel toward the focus point.
- **Standing and turning.** `stop` is `ai:hold`: the engine ends the pending move request (so its idle
  watchdog has none to count) and idles with a turn in place type. `face` puts the focus on the target
  and holds. The engine then turns the body in place when the focus leaves the aim tracker's yaw limit,
  by the demon's `turnParms` entry for the idle turn type; inside the limit the barrel tracks and the
  body stays. A state waits for the turn until the body faces the target, stops changing, or its time is
  up. No move or turn request is left pending on a demon that stands.

### Who a demon fights, and how its hits land (R-TG1)

Who is DOOM 2016's; how is Eternal's (owner, 2026-11-23: ports target as 2016's demons do).

- **The relations.** 2016 keeps every demon's social relations in its senses and rebuilds them every think, whatever
  drives the demon: players and bots alike, demons, with the respect and emotion its faction graph gives (a SnapMap team
  makes the faction `team_<n>_demon`) or what it perceived (being hurt raises it). Snapmap+'s `ai:relations()` reads
  them; `A.relations` hands them to the brain. A port's faction is its stand-in's (the SnapMap contract).
- **The pick.** 2016's state machines pick from them with `Shared_SocialRelationAvailable`; a scripted demon runs none,
  so the SDK's `enemy_target.lua` is that condition (bands by name, playersOnly / noPlayers, the awareness band,
  filterOutOffLimits, 10,000 units, the nearest of the most hostile emotion). The library's own
  `Shared_SocialRelationAvailable` is evaluated with it: `setActionTarget` leaves the pick pending,
  `Shared_ActionTargetObsolete` sees a different pick, and a state's `commitActionTarget` makes it the engine's enemy,
  so a graph's re-pick points switch targets (the Tyrant's: `engage_primary` to `check_primary`).
  The class names every field it hands to the rule, so the coverage ledger credits the class whatever SDK an emit
  reads: the bands, playersOnly / noPlayers, ambientOnly, filterOutOffLimits (an actor the engine marks off-limits,
  a sync interaction's instigator: 2016's idActor `offLimits`, Eternal's actor flag; Snapmap+'s `e:off_limits()`),
  and Eternal's own range (maxRange in metres, or the temp memory's value under rangeString; use2DChecks on the
  ground plane).
  `enemy_snapmap.acquire` gives 2016's pick at 2016's combat band when the demon holds no enemy there.
- **The hits.** Every hit the library deals names the demon as its attacker (`A.damage`, `A.explode`); the product
  sends a hit with an attacker through the victim's own Damage, so 2016's team rule (one SnapMap team never hurts
  itself), its percepts and its kill credit apply to players, bots and demons alike. The engine's own weapon fire and
  `ae_launchProjectileAtTarget` carry the demon as the projectile's owner.
- **The gate** (`doom2016/checks/targets.py`) fails a script that picks a target by listing players, by the closest
  player or by a team field, or deals a hit without its attacker.

### Pain holds the machine; one demon's kill holds no other (R-SK1)

- **The hold.** While the engine plays a pain that takes the body, the brain does not step its machine
  (`enemy_brain.step`; Eternal's combat FSM is a child of the alert cycle, which is in its pain state). The brain reads
  "a pain plays" as the demon's pain field (`e:pain()`, idAI2 +0x5060) holding a reaction other than the twitches.
- **What ends it.** The field goes back to none only through ClearPain (VK 0x140749F80), which the alert cycle's
  pain, stagger and stagger one-shot states call as they end (a threat-table stagger ends after the aiBehavior's
  staggerLength: watched, R-GK3). Every non-boss path that writes the field outside those states was read
  (SetPainReaction 0x140748710, its 14 calls, and every write of +0x5060 in the image): the debug cvar
  `ai_alwaysStagger` (every AI, every think, from the AI think 0x1403E10C3) and the clip event
  `ae_enterPainState` (event 587). SnapMap logic, scripted damage and a sync reach a pain through the alert cycle;
  a co-op client mirrors the server's field. The rest are the bosses' own components and states. The script event
  `enterPainState` (1450) is behind the alert cycle too (R-GV1, read on both renderers): its handler, a case of
  idAI2's event jump table (VK 0x1414A1FAA / GL 0x1414A214A, code no function holds, so the call lists above missed
  it), calls the networked setter (VK 0x14040C9B0 / GL 0x14040BD50), which calls SetPainReaction on the server. A
  script that wants a pain asks `ai:request_pain(reaction, damage)`, the engine's own pain start run without a hit
  (the brain does so for a wound's requested pain, `enemy_brain.wound_pain_tick`).
- **The deviation, bounded.** A field written behind the alert cycle is never cleared. A stock demon keeps fighting
  while it reads a stagger: none of the field's 66 readers moves the alert cycle (read: the sync filters, the damage
  scale, the twitch choice, the bosses' components; the stagger retaliation checks the alert cycle's own state, not
  the field). A port holds for good. No port carries
  `ae_enterPainState` (the gate's full treatment fails a clip row that does), so only the cvar reaches a port: a bench
  that sets it freezes every port of the map, the one it kills and every other. Stagger a bench's target by damage
  (the roster's `isolation` cases, `python -m tools.roster`), not by the cvar, when another demon's brain is the question.
- **Isolation.** One demon's sync kill changes no other demon's brain: the two-Tyrant sync-kill case
  (`tests/test_sync_kill_isolation.lua`: the stagger, the off-limits player, the kill's bodies bound by
  `eternal_sync`, the death, the hidden target's removal) leaves the other entering states and starting attacks as
  without the kill.

### What the library reads of Eternal beyond the graph (R-AR6)

- **Behaviour keys.** The AI's behaviour-key list is empty unless its entityDef's `aiEditable.behaviorKeys_allowed` or
  `_disabled` is set (`enemy_brain.behavior_keys`, from the demon's own entityDef keys module, its spec's `entity`). On an empty list every keyed
  state and attack is valid and `HasBehaviorKey` is false, as in Eternal (FUN_140762a20, FUN_140a106c0, FUN_1407d6740).
- **Positioning by name.** A link's `positioningParmsDecl`, a reposition's `commonParms.positioningParms` and a
  `dataName` select a positioning decl of the demon's own positionings module (its spec's `positionings`: every one the
  graph names).
- **Pose positions.** `Shared_Reposition` chooses from the demon's `aicomponent/positionawareness` sets (its spec's
  `classes.position_awareness`): an evade node's clip for a dodge, a move offset walked for a base reposition.
- **The aiBehavior.** `minThrowDot` (the throw's facing gate, ShouldTurn's threshold) from the demon's own aiBehavior keys module (its spec's
  `behavior`). Every module of one demon's data carries the demon's name: one Lua state serves every demon of a pack.
- **Losing the player.** When the demon holds no enemy at `AIAWARE_CONFIRMED` after it has engaged, the brain leaves its
  machine (its states' exits first) and hands the demon back to DOOM 2016's own behaviour with Snapmap+'s `ai:release()`
  (the park slot marked released: 2016's alert cycle leaves ExecuteDoomscript), so 2016's search runs; while released the
  brain gives no command, takes no SnapMap order and routes no animation row, because any command takes the demon back.
  It takes the demon back at `CONFIRMED`, its machine starting at its default.
- **The demon's fx conditions.** `FXConditions` raises and ends conditions of the demon's own fx decl with Snapmap+'s
  `play_effect(e, condition)` / `stop_effect(e, condition)` (the big shot's charge tell).
- **The evade clip.** A pose node picks its clip by an anim web variable (its blend `anim[hangoutIndex]`, the brain
  pack's web module `index_scalar`); the brain writes the index of the clip `animation_fits` found landing into that
  variable with Snapmap+'s `ai:anim_variable` before it forces the node, so the clip it tested is the one that plays.
- **Every call exists.** The gate (`python -m doomforge gate <demon>`) checks every Snapmap+ name the emitted scripts call
  against the product's own registration source (`doomforge.doom2016.checks.product_api`); the product stops a mod at a
  call to a name it does not have, even inside `pcall`.

### Walls and ceilings

DOOM Eternal does not walk the Arachnotron freely over walls. Its FSM has a `hangout`: the reposition
step picks a hangout spot with the `default_hangout` positioning parameters (`AITOKEN_HANGOUT_HEAVY`
free, no `gun_severed` wound, 15 seconds between hangouts, at most 7 seconds of travel), the demon
walks to it with the ordinary move system, the transition `ATRON_UseHangout` fires on arrival at the
node, and the state sits on `wall_hangout/idle` or `ceiling_hangout/ceiling_idle`, turns in steps
between the idle's facings, fires its hangout weapon and grenades, and comes down (one demon per spot,
6 seconds at a spot).

The `perch` mode of `enemy_locomotion` serves that sequence for a game whose maps carry no hangout
spots. `find_all` lists every valid spot (a wall or ceiling found by tracing, or a Perch object the
map's author placed) with its walk node, path, travel time, visibility and distance; the reposition
step orders the list and reserves the first spot it can (`reserve`: one demon per spot). The demon walks
to `spot.node` with the engine's move; `at_node` and `spot_valid` are the arrival test. The hangout state
mounts the spot (`mount`, facing an index of the idle's facings), the library places the demon each frame
with its up along the surface, `set_facing_index` turns it between facings, and leaving is `release`
(the dismount; the library owns the 15 second cooldown, from the mount and again from the leave).
`forget` frees the spot of a demon that is gone. Open, to be proven in the game: switching the 2016
demon's gravity and ground snapping off while it is held (`surface_hold`), the traversal clips, and the
eight-leg IK.

## Adding a demon

1. Write `demons/<id>/package.json`; `check` lists what is missing.
2. Body, motion, voice, reactions: the emit pipeline, every stage on the demon's own data
   (`doomforge/ARCHITECTURE.md`, "Adding a DOOM Eternal demon").
3. Mind: write the classes `check` lists into `eternal_classes.lua` (each serves every later
   demon), the demon's attack mechanics, a spec and an entry script.

## Another game, another kind

A source game is a `SourceGame` in `core/sources.py` (`locate`, `decls`, `read_decl`, `brain_gap`); DOOM: The
Dark Ages is declared there and answers that its adapter is not written. Its demons would need
their own readers for models, animation and behaviour, feeding the same facets. A kind is a set of facets and surfaces
like the Enemy kind in `core/kinds.py`: a Player kind (the Eternal suit on the SnapMap player) lists the player's
facets and surfaces and ships a script library that reads and writes the player through the same
general script calls. Neither adds product code: when an SDK needs a fact the product cannot reach
by name, the fix belongs in the product's general calls.
