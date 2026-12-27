"""Offline validator for a ported demon bank, independent of the writer.

It re-reads the emitted ``.bnk`` with its own reader (no import of
``hirc_v113``, ``wwise_ima_multi`` or ``eternal_port``: the field layouts are
written out again here from the Wwise v113 shapes), then checks:

* bank: BKHD first, version 113, bank id = FNV-1 of the file stem (and what
  the id becomes when Snapmap+ serves it as ``<stem>.<sha16>``); every chunk
  walks to EOF; the stem follows the product's rule.
* media: DIDX rows 12 bytes, 16-aligned, inside DATA, no overlap; every wem a
  RIFF/WAVE with codec 2 (IMA) or 0xFFFE (PCM), block align ``36 * channels``
  for IMA; each decodes through vgmstream (an independent decoder) to the
  sample count the port recorded.
* graph: unique HIRC ids, none equal to a DOOM 2016 shipped id; every event's
  actions exist; every action target exists; every container child exists and
  names that container as parent; every node reaches an output bus present in
  DOOM 2016's Init.bnk; every 3D node's attenuation exists; every Sound's
  source resolves to DIDX media of the stated size or its matching source plug-in. Every
  Play event reaches at least one media or Sine leaf; every Stop event's
  targets reach one.
* decls and table: every decl resolves, by the engine's name rule, to an event
  in the bank; every event has a decl; the decl text is the shipped shape;
  every name a caller lists (``--require``, e.g. TY5's frame events) is there.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import struct
import subprocess
import tempfile

from mounts.sdk.core.paths import scratch


def fnv1(s: str) -> int:
    h = 2166136261
    for b in s.lower().encode():
        h = (h * 16777619) & 0xFFFFFFFF
        h ^= b
    return h


class R:
    def __init__(self, b: bytes):
        self.b, self.o = b, 0

    def n(self, fmt: str):
        v = struct.unpack_from("<" + fmt, self.b, self.o)
        self.o += struct.calcsize("<" + fmt)
        return v if len(v) > 1 else v[0]

    def skip(self, k: int):
        self.o += k


def read_modulators(r: R) -> list[int]:
    modulators = []
    for _ in range(r.n("H")):
        control, kind, _accumulate, _parameter, _curve, _scale, points = r.n("IBBBIBH")
        r.skip(12 * points)
        if kind == 2:
            modulators.append(control)
    return modulators


def read_node(r: R) -> dict:
    """v113 NodeBaseParams: returns parent, bus, positioning, attenuation id."""
    r.n("B")                                   # override parent FX
    nfx = r.n("B")
    if nfx:
        r.skip(1 + 7 * nfx)
    r.n("B")                                   # override attachment
    bus, parent = r.n("II")
    r.n("B")                                   # priority bits
    k = r.n("B"); r.skip(k + 4 * k)
    k = r.n("B"); r.skip(k + 8 * k)
    pos = r.n("B")
    att = None
    if pos & 0x01 and pos & 0x08:
        b3, att = r.n("BI")
        if b3 & 0x03 != 1:
            raise ValueError("3D automation in a ported node")
    aux = r.n("B")
    if aux & 0x08:
        r.skip(16)
    r.skip(6)                                  # advanced settings
    for _ in range(r.n("I")):                  # state groups
        r.skip(5)
        r.skip(8 * r.n("H"))
    return dict(bus=bus, parent=parent, pos=pos, att=att, modulators=read_modulators(r))


def parse_bank(raw: bytes) -> dict:
    chunks, o = [], 0
    while o < len(raw):
        tag, size = raw[o:o + 4], struct.unpack_from("<I", raw, o + 4)[0]
        if o + 8 + size > len(raw):
            raise ValueError(f"chunk {tag!r} runs past EOF")
        chunks.append((tag, raw[o + 8:o + 8 + size]))
        o += 8 + size
    d = dict(chunks)
    out = dict(order=[t.decode() for t, _ in chunks], bkhd=struct.unpack_from("<8I", d[b"BKHD"]), media={}, objs={})
    didx, data = d.get(b"DIDX", b""), d.get(b"DATA", b"")
    if len(didx) % 12:
        raise ValueError("DIDX size is not a multiple of 12")
    spans = []
    for i in range(len(didx) // 12):
        wid, off, size = struct.unpack_from("<III", didx, 12 * i)
        if off % 16 or off + size > len(data):
            raise ValueError(f"media {wid} misplaced")
        spans.append((off, off + size))
        out["media"][wid] = data[off:off + size]
    spans.sort()
    if any(a[1] > b[0] for a, b in zip(spans, spans[1:])):
        raise ValueError("DIDX slices overlap")
    hirc = d[b"HIRC"]
    r = R(hirc)
    count = r.n("I")
    for _ in range(count):
        t, size = r.n("BI")
        body = hirc[r.o:r.o + size]
        r.skip(size)
        b = R(body)
        oid = b.n("I")
        if oid in out["objs"]:
            raise ValueError(f"duplicate HIRC id {oid}")
        o = dict(type=t)
        if t == 2:
            o["plugin"], o["stream"], o["source"], o["size"], _bits = b.n("IBIIB")
            if o["plugin"] & 0x0F in (2, 5):
                b.skip(b.n("I"))
            o.update(read_node(b))
        elif t in (5, 6, 7, 9):
            o.update(read_node(b))
            if t == 5:
                b.skip(2 * 3 + 4 * 3 + 2 + 4)
            if t == 6:
                gtype, gid, default, _cv = b.n("BIIB")
                o.update(group_type=gtype, group=gid, default=default)
            o["children"] = [b.n("I") for _ in range(b.n("I"))]
            if t == 5:
                o["playlist"] = [b.n("II")[0] for _ in range(b.n("H"))]
            if t == 6:
                o["switch"] = {}
                for _ in range(b.n("I")):
                    sw = b.n("I")
                    o["switch"][sw] = [b.n("I") for _ in range(b.n("I"))]
                b.skip(14 * b.n("I"))
            if t == 9 and b.n("I") != 0:
                raise ValueError("unsupported layer crossfade or RTPC data")
        elif t == 3:
            o["atype"], o["target"] = b.n("HI")
            b.skip(1)
            k = b.n("B"); b.skip(k + 4 * k)
            k = b.n("B"); b.skip(k + 8 * k)
            fam = o["atype"] & 0xFF00
            if fam == 0x0400:
                b.skip(1); o["bank"] = b.n("I")
            elif fam == 0x0100:
                b.skip(1); b.skip(5 * b.n("I"))
            elif fam == 0x1E00:
                b.skip(14); b.skip(5 * b.n("I"))
            else:
                raise ValueError(f"unexpected action family {fam:#x}")
        elif t == 4:
            o["actions"] = [b.n("I") for _ in range(b.n("I"))]
        elif t == 14:
            cone = b.n("B")
            if cone:
                b.skip(20)
            b.skip(7)
            for _ in range(b.n("B")):
                b.skip(1); b.skip(12 * b.n("H"))
            b.skip(2 + 0)
        elif t == 19:
            o["plugin"] = b.n("I")
            b.skip(b.n("I"))
            if b.n("B"):
                raise ValueError("unexpected plug-in media in ported FX")
            o["modulators"] = read_modulators(b)
            if b.n("H"):
                raise ValueError("unexpected initial FX properties")
        elif t == 22:
            for width in (4, 8):
                count = b.n("B")
                b.skip(count * (1 + width))
            o["modulators"] = read_modulators(b)
        else:
            raise ValueError(f"unexpected HIRC type {t}")
        if b.o != len(body):
            raise ValueError(f"object {oid} (type {t}): {len(body) - b.o} bytes not consumed")
        out["objs"][oid] = o
    if r.o != len(hirc):
        raise ValueError("HIRC has trailing bytes")
    return out


def wem_info(w: bytes) -> dict:
    if w[:4] != b"RIFF" or w[8:12] != b"WAVE":
        raise ValueError("not RIFF/WAVE")
    q, ch = 12, {}
    while q + 8 <= len(w):
        tag, n = w[q:q + 4], struct.unpack_from("<I", w, q + 4)[0]
        ch[tag] = w[q + 8:q + 8 + n]
        q += 8 + n + (n & 1)
    codec, chans, rate, _avg, align, bits = struct.unpack_from("<HHIIHH", ch[b"fmt "], 0)
    return dict(codec=codec, channels=chans, rate=rate, align=align, bits=bits, data=len(ch.get(b"data", b"")))


def engine_event_for_decl(name: str) -> str:
    n = name
    if (n.startswith("play_") or n.startswith("stop_")) and "/" not in n:
        return n
    n = n.lower().replace("\\", "/").rsplit("/", 1)[-1]
    if "." in n:
        n = n.rsplit(".", 1)[0]
    return "play_" + n


def stock_ids(doom_pc: pathlib.Path) -> tuple[set, set]:
    ids, buses = set(), set()
    for p in sorted(doom_pc.glob("*.bnk")):
        raw = p.read_bytes()
        o = 0
        while o < len(raw):
            tag, n = raw[o:o + 4], struct.unpack_from("<I", raw, o + 4)[0]
            body = raw[o + 8:o + 8 + n]
            if tag == b"DIDX":
                ids.update(struct.unpack_from("<I", body, 12 * i)[0] for i in range(n // 12))
            if tag == b"HIRC":
                q, cnt = 4, struct.unpack_from("<I", body, 0)[0]
                for _ in range(cnt):
                    t, ln = body[q], struct.unpack_from("<I", body, q + 1)[0]
                    oid = struct.unpack_from("<I", body, q + 5)[0]
                    ids.add(oid)
                    if p.name == "Init.bnk" and t in (8, 20):
                        buses.add(oid)
                    q += 5 + ln
            o += 8 + n
    return ids, buses


def check(pack: pathlib.Path, doom_pc: pathlib.Path, vgmstream: pathlib.Path | None, require=(), salt=None) -> dict:
    table = json.loads((pack / "sound_events.json").read_text())
    manifest = json.loads((pack / "sound_port.json").read_text())
    salt = salt or table["salt"]
    errors, notes = [], []
    bank_path = pack / table["bank"]
    raw = bank_path.read_bytes()
    stem = bank_path.stem
    if not re.fullmatch(r"[a-z0-9_]+", stem) or not stem.startswith(salt + "_") or any(
            t in stem for t in ("_sp", "_snapmaps", "initial")):
        errors.append(f"bank stem {stem} breaks the product rule")
    b = parse_bank(raw)
    if b["order"][0] != "BKHD" or b["bkhd"][0] != 113:
        errors.append("BKHD is not first or not version 113")
    if b["bkhd"][1] != fnv1(stem):
        errors.append(f"BKHD id {b['bkhd'][1]} != FNV-1({stem})")
    import hashlib
    served = f"{stem}.{hashlib.sha256(raw).hexdigest()[:16]}"
    objs, media = b["objs"], b["media"]
    stock, buses16 = stock_ids(doom_pc)
    clash = sorted(set(objs) & stock) + sorted(set(media) & stock)
    if clash:
        errors.append(f"ids shared with DOOM 2016: {clash[:10]}")
    # media
    sizes = {}
    for wid, w in media.items():
        info = wem_info(w)
        if info["codec"] == 2 and info["align"] != 36 * info["channels"]:
            errors.append(f"media {wid}: IMA block align {info['align']}")
        if info["codec"] not in (2, 0xFFFE):
            errors.append(f"media {wid}: codec {info['codec']:#x}")
        sizes[wid] = len(w)
    # graph
    def node(i):
        return objs.get(i)
    for i, o in objs.items():
        for control in o.get("modulators", ()):
            if objs.get(control, {}).get("type") != 22:
                errors.append(f"{i}: envelope modulator {control} missing")
        if o["type"] in (5, 6, 7, 9):
            for c in o["children"]:
                if c not in objs:
                    errors.append(f"{i}: child {c} missing")
                elif objs[c].get("parent") != i:
                    errors.append(f"{i}: child {c} names parent {objs[c].get('parent')}")
            if o["type"] == 5:
                for pid in o.get("playlist", ()):
                    if objs.get(pid, {}).get("type") == 7:
                        errors.append(f"ranseq {i}: playlist item {pid} is non-playable ActorMixer")
            if o["type"] == 6:
                if o["default"] not in o["switch"]:
                    errors.append(f"switch {i}: default switch has no node list")
                for sw_id, nodes in o["switch"].items():
                    for nid in nodes:
                        if objs.get(nid, {}).get("type") == 7:
                            errors.append(f"switch {i} branch {sw_id}: child {nid} is non-playable ActorMixer")
        if o["type"] in (2, 5, 6, 7, 9):
            j, bus, hops = i, 0, 0
            while j and j in objs and hops < 64:
                if objs[j]["bus"]:
                    bus = objs[j]["bus"]; break
                j, hops = objs[j]["parent"], hops + 1
            if bus not in buses16:
                errors.append(f"{i}: output bus {bus} is not a DOOM 2016 Init.bnk bus")
            if o.get("att") and o["att"] not in objs:
                errors.append(f"{i}: attenuation {o['att']} missing")
        if o["type"] == 2:
            if o["plugin"] & 0x0F in (2, 5):
                generator = objs.get(o["source"], {})
                if generator.get("type") != 19 or generator.get("plugin") != o["plugin"]:
                    errors.append(f"sound {i}: matching FxCustom {o['source']} missing")
            elif o["source"] not in media:
                errors.append(f"sound {i}: media {o['source']} not in DIDX")
            elif o["size"] != sizes[o["source"]]:
                errors.append(f"sound {i}: media size {o['size']} != DIDX {sizes[o['source']]}")

    def leaves(i, acc, depth=0):
        o = objs.get(i)
        if o is None or depth > 64:
            return
        if o["type"] == 2:
            acc.add(i); return
        for c in o.get("children", []):
            leaves(c, acc, depth + 1)
    ev_rows = {r["event_id"]: r for r in table["events"]}
    events = {i: o for i, o in objs.items() if o["type"] == 4}
    for eid, ev in events.items():
        acc = set()
        for a in ev["actions"]:
            if a not in objs or objs[a]["type"] != 3:
                errors.append(f"event {eid}: action {a} missing"); continue
            t = objs[a]["target"]
            if t not in objs:
                errors.append(f"action {a}: target {t} missing"); continue
            if (objs[a]["atype"] & 0xFF00) == 0x0400 and objs[t]["type"] == 7:
                errors.append(
                    f"event {eid} ({ev_rows.get(eid, {}).get('event')}): "
                    f"Play action {a} targets non-playable ActorMixer {t}"
                )
            leaves(t, acc)
        if not acc:
            errors.append(f"event {eid} ({ev_rows.get(eid, {}).get('event')}) reaches no media")
        if eid not in ev_rows:
            errors.append(f"event {eid} is not in the table")
    # decls
    decl_dir = pack / "generated" / "decls" / "sound"
    decls = sorted(p for p in decl_dir.rglob("*.decl"))
    shipped = '{\n\tinherit = "default";\n\tedit = {\n\t}\n}\n'
    for p in decls:
        name = p.relative_to(decl_dir).with_suffix("").as_posix()
        if not name.startswith(f"mods/{salt}/"):
            errors.append(f"decl {name} outside mods/{salt}/")
        ev = engine_event_for_decl(name)
        if fnv1(ev) not in events:
            errors.append(f"decl {name} resolves to {ev}, absent from the bank")
        if p.read_text() != shipped:
            errors.append(f"decl {name} is not the shipped shape")
    if len(decls) != len(events):
        errors.append(f"{len(decls)} decls for {len(events)} events")
    names = {r["event"] for r in table["events"]}
    for req in require:
        want = req.replace("{{salt}}", salt)
        ev = engine_event_for_decl(want if "/" in want else f"mods/{salt}/{want}")
        if ev not in names:
            errors.append(f"required {req} -> {ev} is not emitted")
    # vgmstream
    decoded = 0
    if vgmstream:
        rows = {m["source_id"]: m for m in manifest["media"]}
        by_wem = {int(v): k for k, v in manifest["id_map"].items() if k.startswith("media:")}
        with tempfile.TemporaryDirectory(dir=scratch()) as td:
            for wid, w in media.items():
                src = int(by_wem[wid].split(":")[1])
                f = pathlib.Path(td) / f"{wid}.wem"
                f.write_bytes(w)
                res = subprocess.run([str(vgmstream), "-m", str(f)], capture_output=True, text=True)
                m = re.search(r"stream total samples:\s*(\d+)", res.stdout)
                if res.returncode or not m:
                    errors.append(f"media {wid}: vgmstream cannot read it")
                    continue
                got = int(m.group(1))
                if got != rows[src]["samples"] + (-rows[src]["samples"]) % 64 and got != rows[src]["samples"]:
                    errors.append(f"media {wid}: vgmstream {got} samples, port {rows[src]['samples']}")
                decoded += 1
    counts = dict(bytes=len(raw), events=len(events), actions=sum(o["type"] == 3 for o in objs.values()),
                  sounds=sum(o["type"] == 2 for o in objs.values()), ranseq=sum(o["type"] == 5 for o in objs.values()),
                  switch=sum(o["type"] == 6 for o in objs.values()), actor_mixer=sum(o["type"] == 7 for o in objs.values()),
                  plain_layer=sum(o["type"] == 9 for o in objs.values()),
                  attenuation=sum(o["type"] == 14 for o in objs.values()), fx_custom=sum(o["type"] == 19 for o in objs.values()),
                  media=len(media), media_bytes=sum(sizes.values()), decls=len(decls), vgmstream_decoded=decoded,
                  required=len(require))
    return dict(ok=not errors, errors=errors, counts=counts, bank_id=b["bkhd"][1], served_stem=served,
                served_bank_id=fnv1(served), notes=notes)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pack")
    ap.add_argument("--doom-pc", required=True)
    ap.add_argument("--vgmstream")
    ap.add_argument("--require", nargs="*", default=[])
    ap.add_argument("--require-from-ty5", help="TY5 frame-events.json: every _{{salt}} name in it is required")
    a = ap.parse_args(argv)
    req = list(a.require)
    if a.require_from_ty5:
        req += sorted(set(re.findall(r"[a-z0-9_]+_\{\{salt\}\}", pathlib.Path(a.require_from_ty5).read_text())))
    res = check(pathlib.Path(a.pack), pathlib.Path(a.doom_pc), pathlib.Path(a.vgmstream) if a.vgmstream else None, req)
    print(json.dumps(res, indent=1))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
