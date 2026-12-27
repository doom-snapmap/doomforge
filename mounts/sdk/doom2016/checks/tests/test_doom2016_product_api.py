"""The API conformance check (doomforge.doom2016.checks.product_api): the product's catalogue read from its own
registration source, every name a mod's scripts call checked against it. The planted cases are R-AR6b's fault (the
adapter called ``fx`` and ``fx_stop`` through ``pcall``; every call was silently nothing); the product cases read the
checkout ``SNAPMAP_SDK_LUA`` names and skip plainly without it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mounts.sdk.core import paths as P
from mounts.sdk.doom2016.checks import product_api as PA
from mounts.doom_eternal.eternal import gate

LIB_BASE = r"""
void shs_open_libs(lua_State *L, uint64_t seed)
{
    static const luaL_Reg libs[] = {
        { LUA_GNAME, luaopen_base }, { LUA_STRLIBNAME, luaopen_string }, { LUA_TABLIBNAME, luaopen_table },
    };
    static const char *const removed[] = { "dofile", "loadfile", "load", "require", "collectgarbage", "print", "warn" };
    lua_pushglobaltable(L);
    for (i = 0; i < 7; i++) { lua_pushnil(L); lua_setfield(L, -2, removed[i]); }
    wrap(L, "pcall", guard, 0, 0, NULL);
    lua_pushcfunction(L, sb_print); lua_setfield(L, -2, "print");
    lua_pushcfunction(L, sb_now); lua_setfield(L, -2, "now");
    lua_pop(L, 1);
}
"""
CALLS = r"""
static const struct { const char *name; lua_CFunction fn; } k_calls[] = {
    { "move_to", l_move_to },           { "release", l_release },
};
void reg(void)
{
    static const struct { int kind; const char *name; lua_CFunction fn; } calls[] = {
        { SH_SCRIPT_API_GLOBAL, "play_effect", l_fx },
        { SH_SCRIPT_API_METHOD, "tag", l_tag },
    };
    for (i = 0; i < n; i++) sh_script_api_add(SH_SCRIPT_API_METHOD, k_calls[i].name, k_calls[i].fn);
    for (i = 0; i < m; i++) sh_script_api_add(calls[i].kind, calls[i].name, calls[i].fn);
    sh_script_api_add(SH_SCRIPT_API_GLOBAL, "stop_effect", l_fx_stop);   /* a literal */
    sh_script_api_add(SH_SCRIPT_API_METHOD, SDK_W(C_RECOLOUR), l_recolour);
    lua_setglobal(L, "fsm");
}
"""


def product(tmp_path: Path) -> Path:
    root = tmp_path / "smp"
    (root / "src" / "backend" / "script").mkdir(parents=True)
    (root / "src" / "sdk" / "lua").mkdir(parents=True)
    (root / "src" / "backend" / "sdkwords.h").write_text('X(C_RECOLOUR, "recolour") X(C_GAME, "native")\n')
    (root / "src" / "backend" / "script" / "script_lib_base.c").write_text(LIB_BASE)
    (root / "src" / "backend" / "script" / "script_api_x.c").write_text(CALLS)
    (root / "src" / "sdk" / "lua" / "enemy_weapon.lua").write_text("local W = {}\nfunction W.focus(e) end\nreturn W\n")
    return root


def test_the_catalogue_is_read_from_the_registration_source(tmp_path):
    cat = PA.catalogue(product(tmp_path))
    assert {"play_effect", "stop_effect", "fsm", "now", "print", "pcall", "string", "table", "pairs"} <= cat.globals
    assert not {"dofile", "load", "require", "collectgarbage"} & cat.globals      # removed, and require only re-added
    assert cat.methods == {"move_to", "release", "tag", "recolour"}


def test_the_catalogue_reads_generated_row_headers_and_global_namespaces(tmp_path):
    root = tmp_path / "smp-gen"
    script_dir = root / "src" / "backend" / "script"
    script_dir.mkdir(parents=True)
    (script_dir / "script_lib_base.c").write_text(LIB_BASE)
    (script_dir / "script_api_table.gen.c").write_text(
        'const sh_api_namespace_info SH_API_NAMESPACES[SH_API_NS_COUNT] = {\n'
        '    { "audio", 1, NULL },\n'
        '    { "timer", 0, NULL },\n'
        '    { "fsm", 1, NULL },\n'
        '};\n'
    )
    (script_dir / "script_api_ai.gen.h").write_text(
        'static const sh_script_api_row k_api_ai[] = {\n'
        '    { "destructible", l_destructible, SH_SCRIPT_API_GLOBAL, 0, SH_API_REALM_SERVER, SH_API_TEARDOWN_ENTITY, 1, SH_API_NO_UPVALUE },\n'
        '    { "release", l_release, SH_SCRIPT_API_METHOD, SH_API_KIND_AI, SH_API_REALM_SERVER, SH_API_TEARDOWN_ENTITY, 1, SH_API_NO_UPVALUE },\n'
        '    { "cancel", timer_cancel, SH_SCRIPT_API_FIELD, SH_API_NS_TIMER, SH_API_REALM_SHARED, SH_API_TEARDOWN_TIME, 1, SH_API_NO_UPVALUE },\n'
        '};\n'
    )
    cat = PA.catalogue(root)
    assert {"destructible", "audio", "fsm"} <= cat.globals
    assert "timer" not in cat.globals
    assert cat.methods == {"release"}
    assert "src/backend/script/script_api_ai.gen.h" in cat.sources
    assert "src/backend/script/script_api_table.gen.c" in cat.sources


def test_the_catalogue_reads_domain_modules_in_subdirectories(tmp_path):
    """The module layout: the runtime files stay at the top of src/backend/script and each domain module's files
    move to api/<module>/; both are read."""
    root = product(tmp_path)
    module_dir = root / "src" / "backend" / "script" / "api" / "ai"
    module_dir.mkdir(parents=True)
    (root / "src" / "backend" / "script" / "script_api_x.c").rename(module_dir / "script_api_ai.c")
    (module_dir / "script_api_ai.gen.h").write_text(
        'static const sh_script_api_row k_api_ai[] = {\n'
        '    { "destructible", l_destructible, SH_SCRIPT_API_GLOBAL, 0, SH_API_REALM_SERVER, SH_API_TEARDOWN_ENTITY, 1, SH_API_NO_UPVALUE },\n'
        '};\n'
    )
    cat = PA.catalogue(root)
    assert {"play_effect", "stop_effect", "fsm", "destructible", "print"} <= cat.globals
    assert cat.methods == {"move_to", "release", "tag", "recolour"}
    assert {"src/backend/script/api/ai/script_api_ai.c", "src/backend/script/api/ai/script_api_ai.gen.h",
            "src/backend/script/script_lib_base.c"} <= set(cat.sources)


def test_a_call_to_a_name_the_product_does_not_have_is_found(tmp_path):
    root = product(tmp_path)
    cat = PA.catalogue(root)
    scripts = {"lib/adapter.lua": "\n".join([
        "local M = {}",
        "local function helper(e) return e:position() end",          # a method only a Lua table may define
        "function M.boom(h, e)",
        "  pcall(fx, h, 'FX_DETONATE_START')",                        # R-AR6b: never a product call
        "  local ok = pcall(stop_effect, h)",                         # a product call
        "  local s = ('x'):format(1)",                                 # Lua's string method
        "  e:fx_condition('FX_X', true)",                              # never a product method
        "  e:release()",                                               # a product method
        "  if rawget(_G, 'fx_stop') then end",                         # a probe of a name that does not exist
        "  for i, v in ipairs({}) do print(i, v) end",                 # Lua's own
        "  local t = { focus = function() end }",
        "  t:focus()",                                                 # defined by the scripts
        "  return mine(e)",                                            # set by the scripts below
        "end",
        "function mine(x) return x end",
        "return M",
    ])}
    rows = PA.check(scripts, cat, root / "src" / "sdk" / "lua")
    found = {(r["kind"], r["name"]) for r in rows}
    assert found == {("global", "fx"), ("method", "fx_condition"), ("global", "fx_stop"), ("method", "position")}
    assert next(r for r in rows if r["name"] == "fx")["line"] == 4
    # a block scope: a local of an inner block is no global
    assert PA.check({"a.lua": "do local fx = 1; print(fx) end\nlocal function f(a, b) return a + b end\n"}, cat) == []


def test_an_entity_call_asked_for_by_name_is_found(tmp_path):
    """R-LV8 (dcccd9796): the sync library built its entity calls from a table of names (e[row.name]); one row named a
    call the product does not register, and the guard stopped every sync kill. A probe (e.x == nil, type(e.x)) and a
    string index (e["x"]) are read too; the same on another table is that table's business."""
    root = product(tmp_path)
    cat = PA.catalogue(root)
    scripts = {"lib/sync.lua": "\n".join([
        "local M = {}",
        "M.CALLS = {",
        "  { name = 'release', kind = 'method' },",                   # a product method
        "  { name = 'break_pose_constraint', kind = 'method' },",     # never a product method
        "  { name = 'fields', kind = 'table' },",                     # not a method row
        "}",
        "function M.calls(e)",
        "  for _, row in ipairs(M.CALLS) do local f = e[row.name] end",
        "  if e.wound_hides == nil then return end",                  # a probe of a missing call
        "  if type(e.tag) == 'function' then end",                    # a probe of a product call
        "  local g = e['sync_partner']",                              # a string index of a missing call
        "  local cfg = {}; if cfg.rage == nil then end",              # a table's own field
        "end",
        "return M",
    ])}
    found = {(r["kind"], r["name"]) for r in PA.check(scripts, cat, root / "src" / "sdk" / "lua")}
    assert found == {("asked", "break_pose_constraint"), ("asked", "wound_hides"), ("asked", "sync_partner")}


def test_the_gate_section_fails_on_a_planted_name_and_passes_without(tmp_path):
    root = product(tmp_path)
    sdk = root / "src" / "sdk" / "lua"
    bad = gate.api_check({"lib/x.lua": "pcall(fx, 1)\n"}, sdk, PA)
    assert [r["name"] for r in bad["unknown"]] == ["fx"]
    good = gate.api_check({"lib/x.lua": "pcall(play_effect, 1)\nlocal e = nil\nif e then e:release() end\n"}, sdk, PA)
    assert good["unknown"] == [] and good["methods"] == 4
    assert "error" in gate.api_check({}, None, PA)


def _product_sdk() -> Path | None:
    from mounts.sdk.local_paths import sdk_lua

    v = sdk_lua()
    return v if v is not None and (v.parents[2] / "src" / "backend" / "script").is_dir() else None


@pytest.mark.skipif(_product_sdk() is None, reason="SNAPMAP_SDK_LUA does not name a product checkout's src/sdk/lua")
def test_the_shipped_brain_library_calls_only_what_the_product_has():
    sdk = _product_sdk()
    cat = PA.catalogue(sdk.parents[2])
    assert {"release", "anim_variable", "release_trigger", "animation_fits"} <= cat.methods
    assert {"play_effect", "stop_effect", "end_effects_at_once"} <= cat.fields["render"]
    assert "destructible" in cat.fields["ai"] and "ground_below" in cat.fields["physics"]
    assert {"print", "warn", "on", "store", "enum"} <= cat.globals
    assert {"length", "normalized", "distance", "dot", "cross", "button", "pressed", "clear_move"} <= cat.methods
    assert {"touch", "untouch", "before_player_input", "before_weapon_holster"} <= cat.hooks
    from mounts.doom_eternal.eternal.rules.brain.scripts import ETERNAL, lua_source
    scripts = {name: lua_source({"demon": "example"}, name).read_text(encoding="utf-8") for name in ETERNAL}
    for demon in sorted(p.name for p in (P.REPO / "doomforge" / "demons").iterdir() if (p / "lua").is_dir()):
        for p in (P.REPO / "doomforge" / "demons" / demon / "lua").rglob("*.lua"):
            scripts[f"{demon}/{p.name}"] = p.read_text(encoding="utf-8")
    assert PA.check(scripts, cat, sdk) == []


@pytest.mark.parametrize("built", [False, True])
def test_api_one_scopes_value_types_and_stale_calls(tmp_path, built):
    root = tmp_path / "product"
    runtime = root / "src/backend/script"
    runtime.mkdir(parents=True)
    (runtime / "script_lib_base.c").write_text(LIB_BASE)
    (runtime / "vec3.h").write_text('static const S methods[] = {{"__eq","=="},{"dot","dot"}};')
    api = {
        "namespaces": [{"name": name, "global": True} for name in ("net", "on", "snapmap", "fsm", "entity")] +
                      [{"name": "cmd", "global": False, "call": ":"}],
        "api": [
            {"form": "global", "name": "warn"},
            {"form": "field", "name": "physics.vec3"},
            {"form": "field", "name": "net.send"},
            {"form": "field", "name": "cmd.button"},
            {"form": "method", "on": "sound", "name": "is_playing"},
            {"form": "hook", "name": "before_player_input"},
        ],
    }
    source = root / "src/sdk/api/core/base.json"
    source.parent.mkdir(parents=True)
    source.write_text(json.dumps(api))
    if built:
        (root / "build").mkdir()
        (root / "build/script_api.json").write_text(json.dumps(api))
        source.write_text('{"api": [{"form":"global", "name":"trace"}]}')
    sdk = root / "src/sdk/lua"
    sdk.mkdir()
    (sdk / "enemy.lua").write_text("function on.enemy(def) return on end")
    cat = PA.catalogue(root)
    assert "cmd" not in cat.globals and "__eq" not in cat.methods
    valid = """
        local snapmap, fsm = {}, {}
        snapmap.install(fsm.new())
        do local on = {}; on.player_input() end
        local function helper(net, target)
            net.broadcast()
            local t = {net = "net.bad", on = {player_input = true}, trace = false}
            return type(target.x) == "number" or target.y == nil or target["z"] ~= nil
                or target.pitch == nil or target.yaw == nil or target.roll == nil
        end
        -- on.retired()
        on.before_player_input("test", function(p, cmd)
            local v = physics.vec3(1, 2, 3)
            net.send("host", "test", v:dot(v), cmd:button("USE"))
        end)
        on.enemy("actor")
        warn(store.mod, store.map, store.player, on.list(), on.add, on.unhook)
        local s = {}; s:is_playing()
    """
    assert PA.check({"valid": valid}, cat, sdk) == []
    bad = """
        trace(); entities_near(); play_effect(); is_client(); entity("named")
        do local net = {}; net.own() end
        on.player_input(); net.broadcast(); net["send_to_host"]()
        local stale = physics.old
        if false then local on = {}; on.private() else on.weapon_holster() end
    """
    assert {r["name"] for r in PA.check({"bad": bad}, cat, sdk)} == {
        "trace", "entities_near", "play_effect", "is_client", "on.player_input", "net.broadcast",
        "net.send_to_host", "physics.old", "on.weapon_holster", "entity",
    }


@pytest.mark.skipif(_product_sdk() is None, reason="requires a product checkout")
def test_unbuilt_catalogue_matches_generated_surface(monkeypatch):
    root = _product_sdk().parents[2]
    built = root / "build/script_api.json"
    if not built.exists():
        pytest.skip("no built schema to compare")
    cat = PA.catalogue(root)
    original = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda path: path != built and original(path))
    source = PA.catalogue(root)
    assert (cat.globals, cat.fields, cat.methods, cat.hooks) == (
        source.globals, source.fields, source.methods, source.hooks)
