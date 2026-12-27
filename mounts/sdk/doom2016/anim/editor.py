"""The SnapMap editor's model and animWeb for a ported demon (its Toybox pose).

How stock demons declare it (13954591 installed decls, Baron and Mancubus
``demons/*_enc``): the Toybox row's ``renderInfo.renderModelName`` names a
``<demon>_snapeditor.md6`` md6Def (the demon's own mesh, aliases flagged
``forceLoad``) and ``eventInfo.animWebDecl`` names
``zion/snapmap/demons/<demon>_snapeditor``: an animWeb with one subweb
``editor`` and the four states the editor requests by name, ``idle``,
``hovered``, ``selected`` and ``placed`` (idle loops with ``randomStart``;
hovered and placed play once and return to idle; selected loops; every edge a
5-frame ease-in-ease-out).  Without them the editor draws the bind pose
(TL2: the first ported demon showed a T-pose).

A demon's are built from its own mesh and its own Eternal idle clip
(``combat/idle_01``): Eternal has no editor web or hover/put-down clips, so
every state plays the idle; nothing is borrowed.
"""
from __future__ import annotations

from mounts.sdk.doom2016.anim import naming

# the editor model and web a demon's table names (animation.json "editor"): <md6Def>_snapeditor.md6 and
# snapmap/demons/<demon>_snapeditor; its idle clip is the table's too
STATES = ("hovered", "idle", "placed", "selected")
# state -> (wrap, randomStart, edges as (to, from-end))
_NODES = {
    "hovered": ("WRAP_CLAMP", False, (("idle", True),)),
    "idle": ("WRAP_REPEAT", True, (("hovered", False), ("placed", False), ("selected", False))),
    "placed": ("WRAP_CLAMP", False, (("idle", True),)),
    "selected": ("WRAP_REPEAT", False, (("idle", False), ("placed", False))),
}


def editor_md6def(mesh: str, clip: str, mesh_kits: str | None = None) -> str:
    """``mesh_kits``: the demon's translated ``meshKits`` block.  The editor preview draws this md6Def, so it must hide
    the same ``Gore`` surfaces the game model hides (stock ``*_snapeditor.md6`` carry the block, between
    ``eyeInfoCollection`` and ``userChannelWeightGroupOverride``)."""

    kits = (chr(9) + mesh_kits.strip() + chr(10)) if mesh_kits else ""
    return ("{\n\tinit {\n"
            f"\t\tmesh \"{naming.resource(mesh)}\"\n"
            "\t\toffset ( 0 0 0 )\n\t\tcalcRefBoundsFromJoints 0\n\t}\n"
            "\tuserProps {\n\t}\n\tjointGroups {\n\t}\n\tevents {\n\t}\n"
            "\taliases {\n\t\talias {\n\t\t\tname \"idle/idle\"\n\t\t\tflags {\n\t\t\t\tforceLoad\n\t\t\t}\n"
            f"\t\t\tanim \"{naming.resource(clip)}\"\n\t\t}}\n\t}}\n"
            + md6def_tail(kits=kits) + "}\n")


def md6def_tail(props: str = "", kits: str = "") -> str:
    """Every top-level section a 2016 md6Def's parser requires after ``aliases``, in its order: ``props`` (``props``
    its body, one ``prop`` per attachment), ``eyeInfoCollection 0``, the mesh kits when any (``kits``, a whole block),
    ``userChannelWeightGroupOverride``. Read from the stock md6Defs (``player/mp/tp_body_mp.md6``,
    ``*_snapeditor.md6``). Without ``props`` the engine refuses the parse: TL3 live ("expected 'props'") and R-GK5
    live (an attachment's md6Def: "expected 'props' but found '}'", withdrawn, so the attachment had no model)."""
    return ("\tprops {\n" + props + "\t}\n"
            "\teyeInfoCollection 0 {\n\t}\n"
            + kits +
            "\tuserChannelWeightGroupOverride {\n\t\t\"MD6_WEIGHTGROUP_ALL\"\n\t}\n")


def _edge(to: str, from_end: bool) -> str:
    src_dur = 0 if from_end else 32767
    return ("\t\t\t\t\tedge {\n"
            f"\t\t\t\t\t\ttoState \"{to}\"\n"
            "\t\t\t\t\t\tblendParms {\n"
            "\t\t\t\t\t\t\tsrcAnim \"\"\n\t\t\t\t\t\t\texceptSrcAnim \"\"\n\t\t\t\t\t\t\tdestAnim \"\"\n"
            f"\t\t\t\t\t\t\tsourceStartFrame 0\n\t\t\t\t\t\t\tsourceDuration {src_dur}\n"
            "\t\t\t\t\t\t\tdestStartFrame 0\n\t\t\t\t\t\t\tdestDuration 5\n"
            "\t\t\t\t\t\t\tblendType \"BLEND_EASEIN_EASEOUT\"\n"
            + ("\t\t\t\t\t\t\tsourceEndRelative\n" if from_end else "")
            + "\t\t\t\t\t\t}\n\t\t\t\t\t}\n")


def editor_animweb(clip: str, editor_md6: str, *, resource_prefix=naming.PREFIX) -> str:
    model = resource_prefix + editor_md6
    out = ["{\n\tprops {\n\t\tgridSize 32\n\t\tsnapToGrid 1\n\t\tshowGrid 1\n\t\talwaysShowIntraSubwebLinks 1\n"
           "\t\tdefaultBlendOutWindow 10\n\t\tdefaultBlendDuration 10\n\t\tdefaultBlendType BLEND_LINEAR\n"
           f"\t\tmodelInfos {{\n\t\t\t\"{model}\" \"\"\n\t\t}}\n\t}}\n\tlayers {{\n\t}}\n\tstates {{\n"]
    out += [f"\t\tstate \"{s}\" {{\n\t\t}}\n" for s in STATES]
    out.append("\t}\n\tscalars {\n\t}\n\tsubWebs {\n\t\tsubWeb \"editor\" {\n"
               "\t\t\tprops {\n\t\t\t\tcolor ( 0 1 0.06 1 )\n\t\t\t\thub 0\n\t\t\t\tvisible 1\n\t\t\t}\n")
    for i, s in enumerate(STATES):
        wrap, random_start, edges = _NODES[s]
        out.append(f"\t\t\tnode \"{s}\" {{\n\t\t\t\tprops {{\n\t\t\t\t\tdelta DELTA_DEFAULT\n"
                   f"\t\t\t\t\tpos ( {-256 + 160 * i} -192 0 )\n\t\t\t\t}}\n"
                   "\t\t\t\tblendTrees {\n\t\t\t\t\ttree {\n\t\t\t\t\t\tmodelIndex 0\n\t\t\t\t\t\tblendEq \"anim0\"\n"
                   "\t\t\t\t\t\tanims {\n\t\t\t\t\t\t\talias {\n"
                   f"\t\t\t\t\t\t\t\tname \"{resource_prefix}{clip}\"\n"
                   + ("\t\t\t\t\t\t\t\trandomStart\n" if random_start else "")
                   + f"\t\t\t\t\t\t\t\twrap {wrap}\n"
                   "\t\t\t\t\t\t\t}\n\t\t\t\t\t\t}\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t\tedges {\n")
        out += [_edge(to, end) for to, end in edges]
        out.append("\t\t\t\t}\n\t\t\t}\n")
    out.append("\t\t}\n\t}\n}\n")
    return "".join(out)


_TAIL_ORDER = ("aliases", "props", "eyeInfoCollection", "meshKits", "userChannelWeightGroupOverride")


def md6def_tail_problem(text: str) -> str | None:
    """None when an md6Def's top-level sections from ``aliases`` on are the ones the 2016 parser requires, in its order
    (md6def_tail; ``meshKits`` optional); else one sentence saying what is wrong (the engine refuses such a parse and
    the game withdraws the decl for the session)."""
    import re
    blocks = re.findall(r"^\t([A-Za-z]+)[^\n]*\{", text, re.M)
    if "aliases" not in blocks:
        return None            # nothing to say about the tail of a text without one (a partial md6Def a test builds)
    tail = blocks[blocks.index("aliases"):]
    need = [b for b in _TAIL_ORDER if b != "meshKits" or "meshKits" in tail]
    if tail != need:
        return "its sections after aliases are %s; the 2016 parser needs %s" % (", ".join(tail), ", ".join(need))
    weights = re.search(r"^\tuserChannelWeightGroupOverride\s*\{([^{}]*)\}", text, re.M)
    if weights is not None and '"' not in weights.group(1):
        # live: "expected a string but found '}'" at the block's closing brace, the md6Def withdrawn and every decl
        # that needs it with it (a weapon's hands carrier and its projectile model)
        return ("its userChannelWeightGroupOverride names no weight group; the 2016 parser reads a string there "
                "(stock writes \"MD6_WEIGHTGROUP_ALL\")")
    return None
