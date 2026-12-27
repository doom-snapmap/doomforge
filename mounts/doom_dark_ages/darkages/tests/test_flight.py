"""Compare Dark Ages flyers with the stock 2016 actor and Toybox contracts."""

from pathlib import Path
import subprocess

import pytest

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core import paths
from mounts.doom_dark_ages.darkages import chassis, combat
from mounts.doom_dark_ages.darkages.extract import actor_inheritance
from mounts.doom_dark_ages.darkages.read.presentation import actor_edit, edit
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.doom2016.snapmap import flight, stock
from mounts.sdk.doom2016.units import metres_to_units
from mounts.sdk.local_paths import resolve_local_path

pytestmark = pytest.mark.mounted


def test_source_web_selects_flight_bank_drivers():
    with SOURCE.open("game/dlc/m17_ice_hell/m17_ice_hell") as catalog:
        def bank(actor):
            chain, *_ = actor_inheritance(catalog, actor)
            web = chassis.read_actor(catalog, chain).animation_web
            text = catalog.body(catalog.find("animweb", web)).decode("utf-8-sig")
            return combat.flight_bank_scalars(combat.parse_animweb(text))
        assert bank("ai/superheavy/painelemental") == ["flightRollLeft", "flightRollRight"]
        assert bank("ai/heavy/cacodemon") == []


def test_signed_bank_drives_only_declared_animation_scalars(tmp_path):
    runner = paths.lua_host()
    if not runner.is_file():
        pytest.skip("Doomforge Lua host is unavailable")
    root = Path(__file__).resolve().parents[1]
    sdk = Path(resolve_local_path("SNAPHAK_PRODUCT_ROOT")) / "src/sdk/lua"
    script = tmp_path / "bank.lua"
    script.write_text("""
package.path=arg[1].."/?.lua;"..arg[2].."/?.lua;"..arg[3].."/?.lua;"..package.path
local flight=require("darkages_flight")
local function bind(names)
  return flight.bind({conditions={},actions={states={idShared_MoveTowardEnemy={}},snippets={}}}, {}, {}, names)
end
local bank, calls, m = nil, {}, {mem={}}
local actor={flight_bank=function() return bank end,
  anim_variable=function(_,name,v) calls[#calls+1]=name.."="..v; return true end}
local step=bind({"flightRollLeft","flightRollRight"})
for _,value in ipairs({.5,.5,-.25,0}) do bank=value; step(m,actor) end
assert(table.concat(calls,",")=="flightRollLeft=0.5,flightRollRight=0,flightRollLeft=0,flightRollRight=0.25,flightRollRight=0")
bank=nil; step(m,actor); assert(#calls==5)
bind(nil)({mem={}},{})
bank=-.5; bind({"flightRollRight"})({mem={}},actor); assert(calls[6]=="flightRollRight=0.5")
""", encoding="utf-8")
    result = subprocess.run([runner, script, root / "lua", root.parent / "eternal/lua", sdk],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_native_flight_for_the_source_actor_and_summoned_variants(tmp_path):
    index = StockIndex(resolve_local_path("DOOM_INSTALL"))
    st = stock.StockText(index)
    with SOURCE.open("game/dlc/m17_ice_hell/m17_ice_hell") as catalog:
        for name, flyer, component, speed in (
            ("ai/superheavy/painelemental", True, "painelemental", 6),
            ("ai/heavy/cacodemon", True, "cacodemon", 4),
            ("ai/fodder/lostsoul_pain", True, "lostsoul_proj", 8),
            ("ai/fodder/lostsoul_pain_spit", True, "lostsoul_proj_spit", 8),
            ("ai/superheavy/baron", False, None, None),
        ):
            chain, *_ = actor_inheritance(catalog, name)
            src = actor_edit(catalog, chain)
            behavior = edit(catalog, "aiBehavior", unquote(src.scalar("aiEditable", "behaviors", "decl")))
            assert chassis.uses_flight(behavior.get("movement")) == flyer
            if not flyer:
                assert chassis.read_actor(catalog, chain).flight_component is None
                continue
            member = chassis.flight_component(catalog, unquote(src.scalar("aiConstants", "componentList")))
            assert member == "aicomponent/flight/" + component
            original = edit(catalog, "aiComponent_Flight", member)
            cooked, unsupported = flight.component(original, lambda _: None)
            expected = metres_to_units(speed)
            assert float(cooked.scalar("edit", "flightParms", "speed", "maxRange")) == pytest.approx(expected)
            assert cooked.scalar("edit", "flightParms", "angleForFullRoll", "value")
            assert "maxWalkDistance" in unsupported
            assert cooked.find("edit", "maxWalkDistance") is None

        chain, *_ = actor_inheritance(catalog, "ai/superheavy/painelemental")
        actor = chassis.read_actor(catalog, chain)
        assert actor.flight_component == "aicomponent/flight/painelemental"
        plan = combat.read_combat(catalog, chain, actor)
        assert plan.fights_from_range and not actor.has_projectile_remaps
        entity, donor_name, donor = chassis.write_encounter(tmp_path, index, actor, portrait=False, name="Pain Elemental",
                                                           ranged=plan.fights_from_range)
        web = catalog.find("animWeb", actor.animation_web)
        path = tmp_path / "decls/animweb/body.decl"
        path.parent.mkdir(parents=True)
        path.write_bytes(catalog.body(web))
        report = chassis.write_flight(tmp_path, catalog, actor, entity, "decls/animweb/body")

    native = next(d for d in stock.read(index).values() if d.entitydef == donor_name)
    assert native.toybox["navMeshType"] is None
    assert st.merged("entitydef/" + donor_name).scalar("edit", "aiConstants", "movement", "defaultMovementMode") == '"AIMOVEMODE_AIR"'
    assert donor.find("edit", "aiConstants", "components", "ptr", flight.SLOT, "componentDecl")
    assert entity.scalar("edit", "aiConstants", "movement", "aasName") == donor.scalar("edit", "aiConstants", "movement", "aasName")
    assert entity.scalar("edit", "aiConstants", "movement", "defaultMovementMode") == '"AIMOVEMODE_AIR"'
    tile = parse((tmp_path / "editor/templates/encounter.decl").read_text())
    assert tile.scalar("inherit") == '"' + native.row + '"'
    picker = ("edit", "propertySheets", "item[0]", "properties", "item[4]", "inspector")
    inherited = st.merged("snapeditorentitydef/" + native.row).scalar(*picker)
    assert unquote(tile.scalar(*picker, default=inherited)) == stock.INSPECTOR_RANGED
    assert tile.find("edit", "navMeshType") is None
    decl = unquote(entity.scalar("edit", "aiConstants", "components", "ptr", flight.SLOT, "componentDecl"))
    assert report["component"] == decl
    body = parse((tmp_path / (decl + ".decl")).read_text())
    assert body.scalar("edit", "deathGroundHit") == '"decls/animweb/body/death/ground_hit"'
