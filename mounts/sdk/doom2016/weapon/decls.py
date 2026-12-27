"""Author-layout declarations shared by imported weapon families."""
from mounts.sdk.core.decl import decltext


def nodes(fields):
    result = []
    for key, value in fields.items():
        if isinstance(value, dict):
            result.append(decltext.Node(key, children=nodes(value)))
            continue
        if value is None:
            token = "NULL"
        elif isinstance(value, bool):
            token = str(value).lower()
        elif isinstance(value, str):
            token = decltext.quote(value)
        else:
            token = decltext.fmt(value)
        result.append(decltext.Node(key, token))
    return result


def decl(base, fields):
    return decltext.write(decltext.Node("", children=nodes({"inherit": base, "edit": fields})))


def write(folder, ref, text):
    file = folder / (ref + ".decl")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="ascii")
