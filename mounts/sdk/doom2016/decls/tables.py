"""Native DOOM 2016 table declaration serialization."""

import re

from mounts.sdk.core.decl.decltext import parse, num, unquote


def _g(x: float) -> str:
    text = "%.9g" % x
    return "0" if text in ("-0", "") else text


def table_text(text: str, *, preserve_range: bool = False, output_scale: float = 1.0) -> str:
    """Write a reflected idTech table as a DOOM 2016 table decl.

    Source: ``edit { left, right, table { clamp, curveType (LINEAR, SNAP, SPLINE), _min, _max, values { times[i],
    values[i], numKnots } } }``; an index left out is 0, the lookup is ``_min + (_max - _min) x curve(t)`` (reset:
    clamp off, LINEAR, _min 0, _max 1).  2016: ``{ [clamp] [snap] [spline] min A max B left L right R { t:v, ... } }``
    with the same lookup, and values outside 0..1 are normalised by its parser with min and max adjusted.  The points
    are written as the values the lookup returns (``_min + (_max - _min) x v``) under ``min 0 max 1``: exact for
    every interpolation, because each of them commutes with that scaling. Use preserve_range for consumers that
    also read the normalized curve. output_scale converts the result into the consumer's units."""
    root = parse(text)
    edit = root.get("edit") or root
    table = edit.get("table")
    if table is None:
        raise ValueError("not a table decl")
    lo, hi = num(table.scalar("_min", default="0")) or 0.0, num(table.scalar("_max", default="1"))
    hi = 1.0 if hi is None else hi
    lo *= output_scale
    hi *= output_scale
    vals = table.get("values")
    times, values = {}, {}
    for kind, store in (("times", times), ("values", values)):
        node = vals.get(kind) if vals is not None else None
        for c in (node.children if node is not None else []):
            m = re.match(r"^%s\[(\d+)\]$" % kind, c.key)
            if m and num(c.value) is not None:
                store[int(m.group(1))] = num(c.value)
    n = int(num(vals.scalar("numKnots", default="0")) or 0) if vals is not None else 0
    n = max([n] + [i + 1 for i in list(times) + list(values)])
    if not 1 <= n <= 64:
        raise ValueError("a table of %d knots (2016 reads 1 to 64)" % n)
    words = []
    if table.scalar("clamp") == "true":
        words.append("clamp")
    curve = unquote(table.scalar("curveType", default='"LINEAR"'))
    if curve == "SNAP":
        words.append("snap")
    elif curve == "SPLINE":
        words.append("spline")
    elif curve != "LINEAR":
        raise ValueError("curve type %s" % curve)
    if preserve_range and any(not 0 <= v <= 1 for v in values.values()):
        raise ValueError("2016 cannot preserve normalized knots outside 0..1")
    words += [f"min {_g(lo)} max {_g(hi)}" if preserve_range else "min 0 max 1",
              "left " + _g(num(edit.scalar("left", default="0")) or 0.0),
              "right " + _g(1.0 if num(edit.scalar("right", default="1")) is None else num(edit.scalar("right", default="1")))]
    if not preserve_range:
        values = {i: lo + (hi - lo) * values.get(i, 0.0) for i in range(n)}
    points = ", ".join("%s:%s" % (_g(times.get(i, 0.0)), _g(values.get(i, 0.0))) for i in range(n))
    return "{ %s { %s } }\n" % (" ".join(words), points)
