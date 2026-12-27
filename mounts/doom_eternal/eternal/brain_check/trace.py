"""A brain's transitions over time (a live inspector recording, or the offline replay's trace) against the graph as
Eternal writes it: what Eternal's evaluator would not allow, and what it would have done that the brain did not.

A trace is a list of the inspector's brain records (``brain.enter``, ``brain.exit``, ``brain.link``: ``fsm``,
``state`` / ``from`` / ``to``, ``link``, ``depth``, ``in_state``, ``st`` the script time); the offline replay writes
the same shape (``replay.lua``). The graph is the raw graph (Eternal's own values: ``oracle``).

Checks, each keyed on the graph's own data (no demon name, no state name):

- ``held too long``: a state held past the longest stay the graph allows it. The bound is the smallest, over the
  state's enabled links that need nothing but time (``Shared_DefaultUse`` with no conditions and no timers), of the
  link's ``minSecondsInState``; for a state whose class ends with its own action (``ACTION_ENDS``) and that leaves on
  ``Shared_ChildFinished``, the demon's longest clip (its loop time when the state names one). Only a state with no
  action of its own (``PASSIVE``) is bounded by its links; a state that runs a child FSM or an action is not (its links
  wait for the child's result or, perhaps, the action's end: not read for every class). One second of slack.
- ``min seconds``: a link taken before its ``minSecondsInState`` (not judged from a passthrough resolved at once:
  how Eternal counts its time in state was not read).
- ``timer``: a link taken while a timer it requires was still running (timers replayed from the trace by Eternal's
  rules: set on enter, on exit, on taken; a range counts from its minimum).
- ``re-entry``: a state entered again before its ``minReEnterSeconds`` (twice the value, as Eternal tests it:
  R-AR5 S14) had passed since it was left.
- ``absent`` (a replay of a fixed situation only): a link Eternal's classes say holds there, first of its state's
  judged links, whose state the brain held long enough, and which the brain never took.
"""

from __future__ import annotations

from dataclasses import dataclass

from mounts.doom_eternal.eternal.brain_check import oracle as O

TOL = 1.0                 # seconds of slack on a stay's bound (the think, a blend, the engine's own lag)
GATE_TOL = 0.05           # on a gate's minimum (a think at 30 Hz is 0.033 s)
UNCONDITIONAL = {"Shared_DefaultUse"}
PASSIVE = {"idAIState", "idShared_Default", "idShared_Passthrough", "idShared_Passthrough_Immediate"}
# a state class whose state ends with its own action (an animation, a throw), read: R-AR4 1.1 (the throw ends with
# its action_Animation child), R-AR3 (the carried move); the bound is the demon's longest clip or the state's loop time
ACTION_ENDS = {"idShared_ThrowProjectile", "idShared_Animation", "idShared_PlayAnimation", "idShared_Taunt"}


@dataclass
class Span:
    fsm: str
    state: str
    depth: int
    start: float
    end: float | None = None
    left_by: str | None = None

    @property
    def seconds(self) -> float:
        return (self.end if self.end is not None else self.start) - self.start


def spans(events: list[dict], until: float | None = None) -> list[Span]:
    """The stays of every state, from the trace's enter and link records (a child FSM's state ends when its parent
    takes a link or enters another state at a lower depth)."""
    open_: dict[int, Span] = {}
    out: list[Span] = []

    def close(depth_from: int, t: float, by: str | None) -> None:
        for d in sorted([d for d in open_ if d >= depth_from], reverse=True):
            s = open_.pop(d)
            s.end, s.left_by = t, by if d == depth_from else s.left_by
            out.append(s)

    last = 0.0
    for e in sorted(events, key=lambda e: (e.get("st", 0.0), e.get("seq", 0))):
        t = float(e.get("st", 0.0))
        last = max(last, t)
        kind = e.get("kind")
        depth = int(e.get("depth", 0) or 0)
        if kind == "brain.link":
            close(depth, t, e.get("link"))
            open_[depth] = Span(e.get("fsm"), e.get("to"), depth, t)
        elif kind == "brain.enter":
            close(depth, t, None)
            open_[depth] = Span(e.get("fsm"), e.get("state") or e.get("to"), depth, t)
        elif kind == "brain.exit":
            s = open_.get(depth)
            if s is not None and s.state == e.get("state"):
                close(depth, t, s.left_by)
    end = until if until is not None else last
    for d in sorted(open_, reverse=True):
        s = open_.pop(d)
        s.end = end
        out.append(s)
    return out


class GraphFacts:
    """What the raw graph says about stays, gates and timers."""

    def __init__(self, raw_graph: dict, longest_clip: float | None = None):
        self.states = {(s["fsm"], s["name"]): s for s in raw_graph["states"]}
        # a recording names a link by its name, which Eternal's graphs repeat (two links of one state may share it):
        # a gate is judged only by what every link of that name, from that state to that state, requires
        self.links: dict[tuple, list] = {}
        for l in raw_graph["links"]:
            self.links.setdefault((l["fsm"], l["from"], l["to"], l["name"]), []).append(l)
        self.by_from: dict[tuple, list] = {}
        for l in raw_graph["links"]:
            self.by_from.setdefault((l["fsm"], l["from"]), []).append(l)
        for k in self.by_from:
            self.by_from[k].sort(key=lambda l: (l.get("order") or 0, l.get("index") or 0))
        self.longest_clip = longest_clip

    def bound(self, fsm: str, state: str) -> tuple[float | None, str]:
        s = self.states.get((fsm, state))
        if s is None:
            return None, ""
        best, why = None, ""
        # a state that runs a child FSM is left on its links when the child ends with their code (a DefaultUse link
        # there takes the child's result): only the child's own stays are bounded
        runs_child = bool(s.get("child")) or s["class"] == "idShared_ExecuteChildFSM"
        # a state whose class runs an action (a move, an animation) may hold its links until the action ends; when
        # Eternal evaluates them was not read for every class, so only a state with no action of its own is bounded
        passive = s["class"] in PASSIVE
        for l in ([] if runs_child or not passive else self.by_from.get((fsm, state), [])):
            if l.get("disabled"):
                continue
            p = l["params"] if isinstance(l["params"], dict) else {}
            if l["class"] in UNCONDITIONAL and not p.get("requiredConditions") and not p.get("timers_required"):
                b = O._val(p.get("minSecondsInState"), 0.0)
                if best is None or b < best:
                    best, why = b, f"{l['name']} ({l['class']}) needs only {b:g} s in the state"
        if s["class"] in ACTION_ENDS and any(l["class"] == "Shared_ChildFinished" and not l.get("disabled")
                                            for l in self.by_from.get((fsm, state), [])):
            sp = s["params"] if isinstance(s["params"], dict) else {}
            loop = O._range(sp.get("loopTimeInSeconds"))[1] if "loopTimeInSeconds" in sp else None
            b = loop if loop is not None else self.longest_clip
            if b is not None and (best is None or b < best):
                best, why = b, (f"{s['class']} ends with its action: its loop time {b:g} s" if loop is not None else
                                f"{s['class']} ends with its action: at most the demon's longest clip, {b:.1f} s")
        return best, why

    def timers_on(self, owner: dict, key: str) -> list[tuple[str, float, float]]:
        p = owner.get("params") if isinstance(owner.get("params"), dict) else {}
        return O._timers(p.get(key))


def check(events: list[dict], raw_graph: dict, *, longest_clip: float | None = None, situation=None,
          data: "O.EternalData | None" = None, until: float | None = None) -> list[dict]:
    """Every fault of the trace by the rules above: ``{check, fsm, state, link, at, seconds, bound, why}``."""
    facts = GraphFacts(raw_graph, longest_clip)
    rows: list[dict] = []
    sp = spans(events, until)
    for s in sp:
        b, why = facts.bound(s.fsm, s.state)
        if b is not None and s.seconds > b + TOL:
            rows.append({"check": "held too long", "fsm": s.fsm, "state": s.state, "at": round(s.start, 3),
                         "seconds": round(s.seconds, 3), "bound": round(b, 3),
                         "why": f"held {s.seconds:.1f} s; {why}" + ("" if s.left_by or s.end != until else
                                                                    " (still in it when the trace ends)")})
    # gates and timers along the links
    timers: dict[str, float] = {}           # timer name -> earliest time it may have run out
    last_exit: dict[tuple, float] = {}
    entered_at: dict[tuple, float] = {}
    for e in sorted(events, key=lambda e: (e.get("st", 0.0), e.get("seq", 0))):
        t = float(e.get("st", 0.0))
        kind = e.get("kind")
        if kind == "brain.link":
            src = (e.get("fsm"), e.get("from"))
            cands = [l for l in facts.links.get((e.get("fsm"), e.get("from"), e.get("to"), e.get("link")), [])
                     if not l.get("disabled")]
            if cands:
                ps = [l["params"] if isinstance(l["params"], dict) else {} for l in cands]
                ms = min(O._val(p.get("minSecondsInState"), 0.0) for p in ps)
                in_state = e.get("in_state")
                if in_state is None and src in entered_at:
                    in_state = t - entered_at[src]
                # from a passthrough the evaluator resolves at once, how Eternal counts the time in state was not
                # read: not judged
                through = (facts.states.get(src) or {}).get("class") == "idShared_Passthrough_Immediate"
                if ms and not through and in_state is not None and in_state < ms - GATE_TOL:
                    rows.append({"check": "min seconds", "fsm": src[0], "state": src[1], "link": cands[0]["name"],
                                 "at": t, "seconds": round(in_state, 3), "bound": ms,
                                 "why": f"taken after {in_state:.2f} s; minSecondsInState {ms:g}"})
                required = set.intersection(*[{n for n, _a, _b in O._timers(p.get("timers_required"))} for p in ps])
                for name in sorted(required):
                    if name in timers and t < timers[name] - GATE_TOL:
                        rows.append({"check": "timer", "fsm": src[0], "state": src[1], "link": cands[0]["name"],
                                     "at": t, "seconds": round(timers[name] - t, 3), "bound": 0,
                                     "why": f"taken {timers[name] - t:.2f} s before its timer {name} could run out"})
                fs = facts.states.get(src)
                if fs is not None:
                    for name, lo, _hi in facts.timers_on(fs, "timers_setOnExit"):
                        timers[name] = t + lo
                if len(cands) == 1:
                    for name, lo, _hi in O._timers(ps[0].get("timers_setOnTaken")):
                        timers[name] = t + lo
            last_exit[src] = t
            dst = (e.get("fsm"), e.get("to"))
            _enter(dst, t, facts, timers, last_exit, entered_at, rows)
        elif kind == "brain.enter":
            _enter((e.get("fsm"), e.get("state") or e.get("to")), t, facts, timers, last_exit, entered_at, rows)
        elif kind == "brain.exit":
            last_exit[(e.get("fsm"), e.get("state"))] = t
    if situation is not None and data is not None:
        rows += absent(sp, raw_graph, situation, data)
    return rows


def _enter(key, t, facts, timers, last_exit, entered_at, rows) -> None:
    entered_at[key] = t
    fs = facts.states.get(key)
    if fs is None:
        return
    p = fs["params"] if isinstance(fs["params"], dict) else {}
    re = O._val(p.get("minReEnterSeconds"))
    if re and key in last_exit and t - last_exit[key] < 2 * re - GATE_TOL:
        rows.append({"check": "re-entry", "fsm": key[0], "state": key[1], "at": t,
                     "seconds": round(t - last_exit[key], 3), "bound": 2 * re,
                     "why": f"entered {t - last_exit[key]:.2f} s after it was left; minReEnterSeconds {re:g} (Eternal "
                            f"waits twice that)"})
    for name, lo, _hi in facts.timers_on(fs, "timers_setOnEnter"):
        timers[name] = t + lo


def absent(sp: list[Span], raw_graph: dict, situation: "O.Situation", data: "O.EternalData") -> list[dict]:
    """Links Eternal's classes take in this situation that the brain never took (see the module's docstring)."""
    facts = GraphFacts(raw_graph)
    taken = {s.left_by for s in sp if s.left_by}
    held: dict[tuple, float] = {}
    for s in sp:
        held[(s.fsm, s.state)] = held.get((s.fsm, s.state), 0.0) + s.seconds
    rows = []
    for key, links in facts.by_from.items():
        if held.get(key, 0.0) <= 0:
            continue
        for l in links:
            if l.get("disabled"):
                continue
            p = l["params"] if isinstance(l["params"], dict) else {}
            if l["class"] not in O.CLASSES or p.get("timers_required") or p.get("requiredConditions"):
                break          # a link the oracle cannot judge here comes first: nothing is said about the rest
            want = O.CLASSES[l["class"]][1](data, p, situation)
            if want is None:
                break
            if want:
                need = O._val(p.get("minSecondsInState"), 0.0) + TOL
                if held[key] > need and l["name"] not in taken:
                    rows.append({"check": "absent", "fsm": key[0], "state": key[1], "link": l["name"],
                                 "seconds": round(held[key], 2), "bound": need,
                                 "why": f"{l['class']} holds at {situation.metres:g} m, {situation.angle:g} deg "
                                        f"({O.CLASSES[l['class']][0]}); the state was held {held[key]:.1f} s and "
                                        f"{l['name']} was never taken"})
                break
    return rows


__all__ = ["Span", "spans", "check", "absent", "GraphFacts", "ACTION_ENDS"]
