-- Exercise the source graph's selection and transition handoff in an isolated world.
package.path = "./?.lua;" .. (os.getenv("SNAPMAP_SDK_LUA") or ".") .. "/?.lua;" .. package.path
local units = require("units").UNITS_PER_METRE
local attack = {attackName="swipe", viaNode="strike",
                validationCriteria={validatorTypes="VALIDATE_DISTANCE", distanceRange={maxRange=3 * units}}}
local category = {name="default", nodes={{params={name="swing", attackList={attack}}}}}
local api = require("eternal_classes").build({attackgraph={edit={subGraphs={{params=category}}}}})
local C, S, N = api.conditions, api.actions.states, api.actions.snippets
local e = {x=0, z=0}
local a = {x=6, z=0, id=1}
local b = {x=2, z=0, id=2}
local peer = {x=0, z=0}
local enemy, focus, turn, flags, role, path, now = a, nil, nil, "", "ROLE_NONE", 5, 0
local peers = {{monster_type="AI_MONSTER_PEER", entity=peer}}
local A = {
  enemy=function() return enemy end, set_enemy=function(_, t) enemy=t end,
  focus=function(_, t) focus=t end, generation=function(t) return t.id end,
  alive=function(t) return t and not t.dead end,
  is_player=function() return false end,
  relations=function() return {{entity=a, awareness="confirmed", respect="peer", emotion="destroy"},
                                {entity=b, awareness="confirmed", respect="peer", emotion="destroy"}} end,
  other_ais=function() return peers end,
  flat_distance=function(o,t) return math.abs(o.x-t.x)*units end,
  distance=function(o,t) return math.sqrt((o.x-t.x)^2+(o.z-t.z)^2)*units end,
  height_delta=function(o,t) return (t.z-o.z)*units end,
  angle_to=function(_,t) return t.angle or 0 end,
  current_animation=function() return nil end,
  anim_custom_flags=function() return flags end,
  attack_valid=function() return true end,
  path_length=function() return path end, encounter_role=function() return role end,
  face=function(_, t) turn=t;return true end, turn_done=function() return false end,
  stop=function() turn=nil end,
}
local m = {mem={}, adapter=A, now=function() return now end, uniform=function() return 0 end, random=function() return 1 end}
local ctx = {A=A, e=e, m=m, pipe={}}
flags = "AW_CF_ATTACK"
assert(not C.Shared_ShouldAttack_Social(ctx, {waitForPendingAttackCheck=1}))
api.frame_event(m, e, "ae_makeAttackCheck")
assert(C.Shared_ShouldAttack_Social(ctx, {maxRange=5}) == "TRANSCODE_ATTACK")
assert(ctx.pipe.attack_target == b and enemy == a and not m.mem.__pending_attack)
api.on_pipe(ctx, ctx.pipe)
assert(enemy == b and m.mem.__pending_attack.name == "swipe")
assert(C.idAICondition_Shared_ActionTargetRelation(ctx, {maxEmotion="EMOTION_DESTROY"}))
assert(not C.idAICondition_Shared_ActionTargetRelation(ctx, {minRespect="RESPECT_LEADER"}))
assert(C.idAICondition_Shared_InsurePendingTargets(ctx))
local filter = {monsters="AI_MONSTER_PEER", filters="I_AM_CLOSEST"}
assert(C.idAICondition_Shared_TargetFilter_IdealRole(ctx,filter))
peer.x = 1
assert(not C.idAICondition_Shared_TargetFilter_IdealRole(ctx,filter))
b.z = -1
assert(C.idAICondition_Shared_TargetFilter_RangeAngle(ctx,{range={maxRange=2},use2Dchecks=true}))
assert(not C.idAICondition_Shared_TargetFilter_RangeAngle(ctx,{range={maxRange=2}}))
b.angle = -90
assert(C.idAICondition_Shared_EnemyInArc(ctx,{arcDirection={value=270},arcWidth={value=90}}))
assert(not C.idAICondition_Shared_EnemyInArc(ctx,{arcDirection=90,arcWidth=90}))
local move = {range=3, heightTolerance=2}
assert(not C.Shared_ShouldMoveTowardEnemy(ctx,move))
b.z = -4
assert(C.Shared_ShouldMoveTowardEnemy(ctx,move))
role = "ROLE_DEFEND"
assert(not C.Shared_ShouldMoveTowardEnemy(ctx,move))
N.idAISnippet_Shared_TransientFocusSettings(ctx,{})
assert(focus == b)
local board = {memoryKey="rotate"}
N.idAISnippet_Shared_SetBlackboardFromPendingTarget(ctx,board)
m.mem.__action_target, enemy, flags = a, a, ""
local face = S.idShared_FaceEntityInBlackboard
face.enter(ctx,board)
assert(turn == b and not face.finished(ctx))
b.id = 3
face.update(ctx)
assert(face.finished(ctx))
face.exit(ctx)
N.idAISnippet_Shared_RemoveTempMemoryKey(ctx,{keyName=board.memoryKey})
assert(not m.mem.rotate)
api.frame_event(m,e,"ae_playAdditiveAnim",{"one"})
api.frame_event(m,e,"ae_playAdditiveAnim",{"two"})
N.idAISnippet_Shared_StopAdditiveAnim(ctx,{animKeys={"one"}})
assert(not m.mem.__additives.one and m.mem.__additives.two)
api.frame_event(m,e,"ae_stopAdditiveAnim",{"two"})
assert(not next(m.mem.__additives))
local adapter = require("adapter_product")
local x = adapter.new({web_prefix="a/",monster_type="AI_MONSTER_PEER"})
local y = adapter.new({web_prefix="b/"})
e.monster_type = function() return "AI_MONSTER_GENERIC" end
e.data = function() return {} end
x.publish_intent(e,nil)
assert(y.monster_type(e) == "AI_MONSTER_PEER")
x.forget(e)
assert(y.monster_type(e) == "AI_MONSTER_GENERIC")
