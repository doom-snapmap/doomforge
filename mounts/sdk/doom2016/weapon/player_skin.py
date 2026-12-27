"""Stock player model inheritance and complete attachment tables for custom meshes."""
from mounts.sdk.doom2016.anim import decltree
from mounts.sdk.doom2016.weapon import view

FP = "player/fp_hands.md6"
TP = "player/mp/tp_body_mp.md6"


def stock_def(stock, name):
    return decltree.parse_text(stock.read(f"generated/decls/md6def/{name}.decl").decode("latin-1"))


def props(stock, name):
    # Changing a mesh can reset inherited tags. Materialize the entire
    # chain. A single decl can intentionally repeat a prop.
    doc = stock_def(stock, name)
    parent = doc.find("init").find("inherit")
    inherited = props(stock, parent.name) if parent else []
    local = doc.find("props").all("prop")
    replaced = {p.name for p in local}
    return [p for p in inherited if p.name not in replaced] + local


def definition(stock, name, path):
    decl = decltree.parse_text(view.md6(path + "mesh"))
    decl.find("init").children = [decltree.leaf("inherit", decltree.q(name)),
                                  decltree.leaf("mesh", decltree.q(path + "mesh"))]
    decl.find("props").children = props(stock, name)
    if name == TP:
        # The 91-joint aligned body has no inherited location groups. A
        # fallback contact can report the root or hips during a sync.
        decl.find("jointGroups").children.append(decltree.block(
            "damageGroup", decltree.q("Hips"), children=[decltree.leaf("origin"), decltree.leaf("hips")]))
    return decltree.write(decl)
