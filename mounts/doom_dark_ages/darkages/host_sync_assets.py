"""Keep 2016 equipment and AI-initiated performances on the imported creature."""

from copy import deepcopy
from hashlib import sha256
from pathlib import PurePosixPath

from mounts.sdk.core.decl.decltext import quote, unquote, write
from mounts.doom_dark_ages.darkages.host_sync_mesh import attachments
from mounts.doom_dark_ages.darkages.host_sync_rig import Fit, UnsupportedAnatomy
from mounts.doom_dark_ages.darkages.sync_assets import _write
from mounts.doom_dark_ages.darkages import sync_cast
from mounts.doom_dark_ages.darkages.sync_contract import _add_actor_node
from mounts.sdk.doom2016.anim import decltree as web
from mounts.sdk.doom2016.decls.build import block, kv
from mounts.sdk.doom2016.snapmap.stock import StockText, items
from mounts.sdk.doom2016.model.md6_codec import parse_mesh


def _stock_model(stock, name):
    chain = []
    seen = set()
    while name and name not in seen:
        seen.add(name)
        model = web.parse_text(stock.text("md6def/" + name))
        chain.append(model)
        init = model.find("init")
        inherit = init.value("inherit")
        name = web.unq(inherit) if inherit else None
    if name:
        raise ValueError(f"Cyclic stock model inheritance at {name}")
    mesh = next((m.find("init").value("mesh") for m in chain if m.find("init").value("mesh")), None)
    if not mesh:
        raise ValueError(f"Stock model has no mesh in its inheritance chain: {sorted(seen)}")
    return chain, web.unq(mesh)


def _events(stock, target, clip, replacement, wounds, mapping, omitted):
    events = stock.find("events")
    donor = events.find("anim",clip) if events else None
    if donor is None:
        return
    dest = target.find("events")
    converted = dest.find("anim", replacement)
    if converted is None:
        converted = web.block("anim",web.q(replacement))
        dest.children.append(converted)
    for event in donor.all("event"):
        row = deepcopy(event)
        if row.name == "ae_goreEnableByName":
            old = web.unq(row.value("string"))
            match = mapping.get(old)
            if not match or wounds.get(match,{}).get("status")!="wound-geometry":
                omitted.append({"clip":clip,"frame":int(row.value("frame")),"source_wound":old})
                continue
            row.find("string").head[1] = web.q(match)
        converted.children.append(row)


def _active_web(source, states):
    root = deepcopy(source)
    wanted = {*states,("null","null")}
    root.find("states").children = [n for n in root.find("states").children if n.name in {s for _,s in wanted}]
    groups = root.find("subWebs")
    groups.children = [s for s in groups.children if s.name in {g for g,_ in wanted}]
    for g in groups.children:
        g.children = [n for n in g.children if n.key!="node" or (g.name,n.name) in wanted]
    info = root.find("props").find("modelInfos")
    trees = [tree for group in groups.children for node in group.all("node") for tree in node.find("blendTrees").all("tree")]
    used = sorted({int(t.value("modelIndex")) for t in trees})
    for t in trees:
        t.find("modelIndex").head[1] = str(used.index(int(t.value("modelIndex"))))
    info.children = [info.children[i] for i in used]
    return root,info


def _mode(edit):
    if unquote(edit.scalar("syncType")) == "SYNC_AI_ON_PLAYER":
        return "reverse"
    if edit.scalar("playerRequirements","requiredBerserk") == "true":
        return "berserk"
    if unquote(edit.scalar("playerRequirements","requiredEquipt")):
        return "equipment"
    return None


def write_host_mode_assets(stock, folder, salt, *, donor_entity, helper_models, presentation,
                           target_model="meshes/body.md6", execution_fit=None, forward_cast=None):
    """Return the native selectors and private casts to append to aiConstants.syncMelee."""
    stock = stock if isinstance(stock,StockText) else StockText(stock)
    host = stock.merged("entitydef/"+donor_entity)
    native = host.find("edit","aiConstants","syncMelee")
    selectors = {}
    for group in items(native.get("syncGroups")):
        for ref in items(group.get("syncInteractions")):
            name = unquote(ref.value)
            e = stock.merged("syncinteractions/"+name).get("edit")
            if mode := _mode(e):
                selectors[name] = {"mode":mode,"states":[(unquote(a.scalar("subwebName")),unquote(a.scalar("stateName")))
                                            for a in items(e.find("animations","anims"))]}
    if not selectors:
        return {"casts":[],"interactions":[],"selector_refs":{},"states":[],"unsupported_states":{}}

    actor_model = unquote(host.scalar("edit","renderModelInfo","model"))
    family = str(PurePosixPath(actor_model).parent.parent)+"/"
    recipe = execution_fit or {}
    donor_models, donor_mesh = _stock_model(stock, actor_model)
    actor_model_names = {actor_model} | {
        web.unq(m.find("init").value("inherit")) for m in donor_models if m.find("init").value("inherit")
    }
    shapes = {family+name:role for name,role in recipe.get("cuts",{}).items()} if recipe.get("donor_model") in actor_model_names else {}
    donor = stock.index.read(parse_mesh(stock.index.read(donor_mesh)).skeleton_name.decode())
    template = (folder/target_model).with_suffix(".bmd6skl").read_bytes()
    try:
        fit = Fit(template,donor)
    except UnsupportedAnatomy as exc:
        return {"casts":[],"interactions":[],"selector_refs":{},"states":[],"unsupported_states":{
            "/".join(s):{"reason":str(exc),"models":[actor_model,target_model]}
            for row in selectors.values() for s in row["states"]}}
    actor_path = folder/(target_model+".decl")
    actor = web.parse_text(actor_path.read_text(encoding="utf-8"))
    body_web_path = folder/"decls/animweb/body.decl"
    body_web = web.parse_text(body_web_path.read_text(encoding="utf-8"))
    owned = "animations/sync/host/"
    for table in ("events", "aliases"):
        section = actor.find(table)
        section.children = [r for r in section.children if not (r.name or web.unq(r.value("anim",'""'))).startswith(owned)]
    for group in body_web.find("subWebs").all("subWeb"):
        for node in group.all("node"):
            clips = [web.unq(a.value("name")) for t in node.find("blendTrees").all("tree")
                     for a in t.find("anims").all("alias")]
            if clips and all(c.startswith(owned) for c in clips):
                group.children.remove(node)
    casts, natives, converted, emitted, omitted, source_helpers, unsupported = [], {}, {}, {}, [], {}, {}
    for idx, ref in enumerate(items(native.get("syncMeleeEntityDefs"))):
        name = unquote(ref.value)
        original = stock.merged("entitydef/"+name).get("edit")
        parts = items(original.get("participants"))
        backwards = any(unquote(p.scalar("type"))=="TARGET" and unquote(p.scalar("entityDef"))=="player" for p in parts)
        eligible = {st for row in selectors.values() if (row["mode"]=="reverse")==backwards for st in row["states"]}
        if not eligible:
            continue
        source_web = unquote(original.scalar("animWeb"))
        web_ref = f"decls/animweb/sync/host{idx}"
        template_web = web.parse_text(stock.text("animweb/"+source_web))
        original_infos = template_web.find("props").find("modelInfos").children
        for sub,state in sorted(eligible):
            g = template_web.find("subWebs").find("subWeb",sub)
            n = g.find("node",state) if g else None
            required = {web.unq(original_infos[int(t.value("modelIndex"))].key) for t in
                        (n.find("blendTrees").all("tree") if n else [])}
            cuts = {m for m in required if (m.startswith(family) or "/characters/monsters/" in m) and m not in actor_model_names}
            missing = sorted(m for m in cuts if m not in shapes or recipe.get("split_model") not in helper_models)
            if not n or missing:
                key = "/".join((sub,state))
                if missing or key not in unsupported:
                    unsupported[key] = {"reason":"no source cut fit" if n else "missing native state","models":missing}
                eligible.remove((sub,state))
        if not eligible:
            continue
        root,info = _active_web(template_web,eligible)
        active_models = {web.unq(m.key) for m in info.children}
        entities = {}
        for which in ("participants","thirdPersonParticipants"):
            for p in items(original.get(which)):
                ent = unquote(p.scalar("entityDef"))
                if not ent or not stock.has("entitydef/"+ent):
                    continue
                mod = unquote(stock.merged("entitydef/"+ent).scalar("edit","renderModelInfo","model"))
                if mod in actor_model_names:
                    entities[ent] = "entities/actor"
                elif unquote(p.scalar("type"))=="HELPER" and mod in active_models and mod in shapes:
                    stem = "sync/host/"+PurePosixPath(mod).stem
                    replacement = "meshes/"+stem+".md6"
                    chain, mesh_path = _stock_model(stock, mod)
                    src = chain[0]
                    mesh = parse_mesh(stock.index.read(mesh_path))
                    natives[mod] = mesh,stock.index.read(mesh.skeleton_name.decode())
                    source_helpers[mod] = replacement
                    target_mesh = web.q("meshes/"+stem+".md6mesh")
                    if entry := src.find("init").find("mesh"):
                        entry.head[1] = target_mesh
                    else:
                        src.find("init").children.append(web.leaf("mesh", target_mesh))
                    _write(folder,replacement+".decl",web.write(src))
                    entities[ent] = "entities/"+stem
                    _write(folder,entities[ent]+".decl",write(block("",kv("inherit",quote(ent)),block("edit",
                           block("renderModelInfo",kv("model",quote(replacement)))))))
        for g in root.find("subWebs").children:
            for node in g.all("node"):
                for tree in node.find("blendTrees").all("tree"):
                    model = web.unq(info.children[int(tree.value("modelIndex"))].key)
                    if model not in actor_model_names:
                        continue
                    for alias in tree.find("anims").all("alias"):
                        source = web.unq(alias.value("name"))
                        if source=="_default.md6anim":
                            continue
                        if source not in converted:
                            primary = "animations/sync/host/"+sha256(source.encode()).hexdigest()[:16]
                            data = fit.carry(stock.index.read(source),template,f"md6/mods/{salt}/body.md6skl")
                            _write(folder,primary+".bmd6anim",data)
                            converted[source] = primary+".md6anim"
                            for donor_model in reversed(donor_models):
                                _events(donor_model,actor,source,converted[source],presentation.get("wounds",{}),
                                        recipe.get("wounds",{}),omitted)
                            actor.find("aliases").children.append(web.block("alias",children=[web.leaf("name",web.q(converted[source])),
                                                            web.block("flags"),web.leaf("anim",web.q(converted[source]))]))
                        tag = info.children[int(tree.value("modelIndex"))].name
                        if not tag:
                            _add_actor_node(body_web,g.name,node.name,converted[source],alias.value("wrap","WRAP_CLAMP"))
                        alias.find("name").head[1] = web.q(converted[source])
        for m in info.children:
            src = web.unq(m.key)
            m.head[0] = web.q(target_model if src in actor_model_names else source_helpers.get(src,src))
        for which in ("participants","thirdPersonParticipants"):
            for p in items(original.get(which)):
                old = unquote(p.scalar("entityDef"))
                if old in entities:
                    p.set("entityDef",quote(entities[old]))
        original.set("animWeb",quote(web_ref))
        original.set("syncAnim",quote(web_ref+"/null/null"))
        if original.get("thirdPersonFallbackAnim"):
            original.set("thirdPersonFallbackAnim",quote(web_ref+"/"+"/".join(sorted(eligible)[0])))
        ent_ref = f"entities/sync/host{idx}"
        if forward_cast and not backwards:
            ent_ref = forward_cast
            sync_cast.combine(stock, folder, forward_cast, original, root)
        else:
            _write(folder,web_ref+".decl",web.write(root))
            _write(folder,ent_ref+".decl",write(block("",kv("class",quote("idSyncEntity")),original)))
            casts.append(ent_ref)
        emitted[ent_ref] = {"donor":name,"reverse":backwards,"states":["/".join(x) for x in sorted(eligible)],
                            "participants":entities}
    geometry, cuts = attachments(folder,helper_models,presentation,donor,natives,recipe,shapes)
    for name,data in geometry.items():
        _write(folder,source_helpers[name].removesuffix(".md6")+".bmd6model",data)
    actor_path.write_text(web.write(actor),encoding="utf-8")
    body_web_path.write_text(web.write(body_web),encoding="utf-8")
    available = {s for cast in emitted.values() for s in cast["states"]}
    unsupported = {s:r for s,r in unsupported.items() if s not in available}
    refs = {}
    for name,row in selectors.items():
        supported = [s for s in row["states"] if "/".join(s) in available]
        if supported==row["states"]:
            refs[name] = name
        elif supported:
            ref = "decls/syncinteractions/host/"+sha256(name.encode()).hexdigest()[:16]
            base = stock.merged("syncinteractions/"+name)
            table = base.find("edit","animations","anims")
            rows = [r for r in items(table) if (unquote(r.scalar("subwebName")),unquote(r.scalar("stateName"))) in supported]
            for i,r in enumerate(rows):
                r.key = f"item[{i}]"
            table.children = [kv("num",str(len(rows))),*rows]
            _write(folder,ref+".decl",write(block("",base.get("edit"))))
            refs[name] = ref
    return {"casts":casts,"interactions":list(refs.values()),"selector_refs":refs,"states":sorted(available),"native_casts":emitted,"native_clips":converted,
            "cut_geometry":cuts,"unmatched_host_wounds":omitted,"unsupported_states":unsupported}
