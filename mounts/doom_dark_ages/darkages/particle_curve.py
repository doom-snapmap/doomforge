"""Read normalized-age linear tables on particles and moving ribbon paths."""

from mounts.sdk.core.decl.decltext import parse, unquote


def points(catalog, name):
    asset = catalog.find("table", name) or catalog.group_assets("core", "table", {name}).get(name.casefold())
    if not asset:
        raise ValueError(f"Missing particle curve {name}")
    table = parse(catalog.body(asset).decode()).find("edit", "table")
    if not table or unquote(table.scalar("curveType", default='"LINEAR"')) != "LINEAR":
        raise ValueError(f"Unsupported particle curve interpolation on {name}")
    values = table.get("values")
    count = int(values.scalar("numKnots", default="0")) if values else 0
    if not count:
        raise ValueError(f"Empty particle curve {name}")
    low = float(table.scalar("_min", default="0"))
    high = float(table.scalar("_max", default="1"))
    return [[float(values.scalar("times", f"times[{i}]", default="0")),
             low + (high-low)*float(values.scalar("values", f"values[{i}]", default="0"))]
            for i in range(count)]
