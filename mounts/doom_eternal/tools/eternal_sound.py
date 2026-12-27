"""Eternal-side Wwise sound extractor -- the IMPORT stage of the doomforge sound pipeline.

Parallel to tools/sound/export.py (the DOOM 2016 side). DOOM Eternal ships its
audio differently from 2016: instead of `.bnk` banks + a human-readable
`soundbanksinfo.xml`, it ships a BINARY `soundmetadata.bin` (event name -> media
record) plus `.pck` Wwise packages and `.snd` streamed-media containers, under
`$ETERNAL_INSTALL/base/sound/soundbanks/pc/`.

This tool: parse soundmetadata.bin (event name -> media id / container / offset),
pull the .wem from the container, decode via vgmstream (reused from export.py).

RE STATUS: the header (a container table) is parsed; the per-event record layout
is being reverse-engineered with `--dump <event-substr>` before the extractor is
wired. Run:  python tools/sound/eternal_sound.py --dump tyrant_stomp
"""
import re, struct, sys, argparse
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
try:
    from mounts.sdk.core.checkout import local_paths_file
except ImportError:  # run as a plain script: the repo root is not on sys.path
    sys.path.insert(0, str(REPO))
    from mounts.sdk.core.checkout import local_paths_file  # noqa: E402


def eternal_install():
    m = re.search(r'\$ETERNAL_INSTALL\s*=\s*"([^"]+)"',
                  local_paths_file().read_text(encoding="utf-8", errors="replace"))
    if not m:
        raise SystemExit("no $ETERNAL_INSTALL in " + str(local_paths_file()))
    return Path(m.group(1))


def banks_dir():
    return eternal_install() / "base" / "sound" / "soundbanks" / "pc"


def parse_header(b):
    """Header = [u32 a][u32 c] then a container table of [u32 len][name][u32 id].
    Returns {a, c, containers:[(name,id)], table_end}."""
    a, c = struct.unpack_from("<II", b, 0)
    off = 8
    containers = []
    while off + 4 <= len(b):
        ln = struct.unpack_from("<I", b, off)[0]
        if ln == 0 or ln > 64 or off + 8 + ln > len(b):
            break
        name = b[off + 4:off + 4 + ln]
        if not all(32 <= x < 127 for x in name):
            break
        cid = struct.unpack_from("<I", b, off + 4 + ln)[0]
        containers.append((name.decode("latin1"), cid))
        off += 4 + ln + 4
    return {"a": a, "c": c, "containers": containers, "table_end": off}


def hexdump(b, start, end, anchor=None):
    for j in range(start & ~0xf, end, 16):
        row = b[j:j + 16]
        hx = " ".join(f"{x:02x}" for x in row)
        asc = "".join(chr(x) if 32 <= x < 127 else "." for x in row)
        mark = " <<<" if anchor is not None and j <= anchor < j + 16 else ""
        print(f"  {j:06x}  {hx:<47}  {asc}{mark}")


def find_records(b, sub):
    """Locate every occurrence of a name-substring; dump the bytes around it so the
    per-event record layout (media id / container-ref / offset / size) can be RE'd."""
    needle = sub.encode("latin1")
    hits, i = [], b.find(needle)
    while i >= 0:
        hits.append(i)
        i = b.find(needle, i + 1)
    return hits


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dump", metavar="SUBSTR", help="hexdump records around a name substring")
    ap.add_argument("--events", metavar="SUBSTR", help="list all event names containing SUBSTR")
    args = ap.parse_args(argv)

    b = (banks_dir() / "soundmetadata.bin").read_bytes()
    hdr = parse_header(b)
    print(f"soundmetadata.bin: {len(b)} bytes")
    print(f"header: a={hdr['a']} c={hdr['c']}  table_end=0x{hdr['table_end']:x}")
    print("containers:")
    for nm, cid in hdr["containers"]:
        print(f"  {nm:<28} id=0x{cid:08x}")

    if args.events:
        txt = b.decode("latin1")
        names = sorted(set(re.findall(r'[Pp]lay_[a-z_0-9]{2,48}', txt)))
        for n in names:
            if args.events.lower() in n.lower():
                print("  " + n)
        return 0

    if args.dump:
        hits = find_records(b, args.dump)
        print(f"\n{len(hits)} record(s) containing '{args.dump}':")
        for i in hits[:6]:
            name_end = i
            while name_end < len(b) and 32 <= b[name_end] < 127:
                name_end += 1
            name = b[i:name_end].decode("latin1")
            print(f"\n--- '{name}' @ 0x{i:x} ---")
            hexdump(b, max(0, i - 32), min(len(b), name_end + 40), anchor=i)
        return 0

    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
