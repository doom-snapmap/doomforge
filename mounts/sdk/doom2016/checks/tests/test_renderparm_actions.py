"""The ordinary per-package gate validates effective render-parameter actions."""
import json

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.checks import decl_refs
from mounts.doom_eternal.eternal.gate import renderparm_check


def script(items, size=None, parent=""):
    inherit = f'inherit = "{parent}";' if parent else ""
    actions = " ".join(f"item[{i}] = {{ {body} }}" for i, body in enumerate(items))
    return "{ " + inherit + " edit = { editEvents = { num = %s; %s } } }" % (len(items) if size is None else size, actions)


def action(target=None):
    field = "" if target is None else f'renderParmParms = {{ declRenderParm = "{target}"; }}'
    return f'name = "tint"; type = "FX_RENDERPARM"; {field}'


def contribution(name):
    return {"path":f"generated/decls/fx/mods/wetstone/{name}.decl"}


@pytest.mark.parametrize("combined",[True,False])
def test_member_owns_the_enabled_actions_and_their_inherited_targets(tmp_path,combined):
    mod = tmp_path/"pack"
    own = {"demon":"mirror_slug","salt":"wetstone","contributions":[contribution("mist"),contribution("shared")]}
    other = {"demon":"drifter","salt":"wetstone","contributions":[contribution("unused"),contribution("shared")]}
    data = {"members":{"mirror_slug":own,"drifter":other}} if combined else own
    (tmp_path/"pack.emit.json").write_text(json.dumps(data))
    names = {"mods/wetstone/local_tint", "bloomcolor", "mods/peerdep0/remote_tint"}
    decls = {("fx","mist"):script([action()+' enabled = false;',action("mods/wetstone/local_tint"),
                                   action("mods/peerdep0/remote_tint"),action("bloomcolor"),action()],4),
             ("fx","shared"):script(['name = "inherited";'],parent="effects/stock_parent"),
             ("fx","unused"):script([action()]),
             ("renderparm","local_tint"):"{ Vec4 }"}
    def stock_tree(kind,name):
        return parse(script([action("bloomcolor")])) if (kind,name)==("fx","effects/stock_parent") else None

    result = renderparm_check("mirror_slug",mod,decls,"wetstone",stock_tree)
    assert result == {"decls":2,"actions":4,"findings":[]}
    if combined:
        row = renderparm_check("drifter",mod,decls,"wetstone",stock_tree)
        assert len(row["findings"]) == 1 and "fx/unused item[0]" in row["findings"][0]
    del decls["fx","shared"]
    assert "missing contributed declaration" in renderparm_check("mirror_slug",mod,decls,"wetstone",stock_tree)["findings"][0]
    # The reflected field check still rejects unknown and wrong-kind names, with the package and recipient types supplied.
    def available(name):
        if name == "effects/stock_parent":
            return {"fx"}
        return {"renderParm"} if name in names else {"material"} if name == "texture_slot" else set()
    check = decl_refs.check(decls,"wetstone",available,stock_tree)
    assert not check["findings"]
    decls["fx","mist"] = script([action("untagged"),action("texture_slot")])
    assert [r["fault"] for r in decl_refs.check(decls,"wetstone",available,stock_tree)["findings"]] == ["missing","mismatch"]


@pytest.mark.parametrize("missing",[None,'','NULL','none'])
def test_null_target_fails_at_the_original_item(missing):
    result = decl_refs.fx_renderparms({("fx","signal"):script([action(missing)])},"wetstone",
                                      [contribution("signal")], lambda kind,name:None)
    assert result["actions"] == 1
    assert result["findings"] == ["fx/signal item[0] tint: missing renderParmParms.declRenderParm"]



def test_native_override_is_checked_from_the_mod_and_sdk_glow_keeps_its_product_default(tmp_path):
    from mounts.doom_eternal.eternal.gate import renderparm_check
    mod = tmp_path/"spark"
    path = mod/"native/generated/decls/fx/stock/death.decl"
    path.parent.mkdir(parents=True)
    (mod/"mod.json").write_text(json.dumps({"snapmap-plus":{"format":2,"salt":"wetstone"}}))
    path.write_text(script([action()]))
    rows = [{"path":"generated/decls/fx/stock/death.decl"}, contribution("local_glow")]
    (tmp_path/"spark.emit.json").write_text(json.dumps({"demon":"slug","salt":"wetstone","contributions":rows}))
    glow = "{\n type effect\n glow {\n strength 1\n }\n}"
    result = renderparm_check("slug",mod,{("fx","local_glow"):glow},"wetstone",lambda *args:None)
    assert result["decls"] == 2 and result["findings"] == [
        "fx/stock/death item[0] tint: missing renderParmParms.declRenderParm"]
