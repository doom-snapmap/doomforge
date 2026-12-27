"""Audio exporter for DOOM/SnapMap Wwise sounds -> wav/mp3/ogg/flac.

Runs in the repository-root .venv (soundfile gives all output formats; no ffmpeg needed).

Pipeline:  decl/event  --(soundbanksinfo.xml ShortName match)-->  wem-id
                        --(scan .bnk DIDX/DATA by id)-->  .wem bytes   [pure Python]
                        --(vgmstream-cli)-->  .wav                     [external decoder]
                        --(soundfile)-->  .mp3/.ogg/.flac/.wav

vgmstream-cli lives in tools/sound/bin/ (or set $VGMSTREAM). See
docs/backlog/wwise-audio-export.md. The ben_ acoustic-kit sounds match by a
different internal name (need HIRC/wwiser for those); most instruments resolve here.

Usage:
  python export.py --selftest                         # prove multi-format export
  python export.py play_noise_kick_tight              # one sound -> exported/
  python export.py play_pianoc4 --formats mp3,ogg
  python export.py --category ins_percussion          # whole category
  python export.py play_noise_kick_tight --locate     # just resolve wem-id
"""
import re, sys, os, struct, argparse, subprocess, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
try:
    from mounts.sdk.core.checkout import local_input, local_paths_file
except ImportError:  # run as a plain script: the repo root is not on sys.path
    sys.path.insert(0, str(REPO))
    from mounts.sdk.core.checkout import local_input, local_paths_file  # noqa: E402
# The stock decls and the decoder are git-ignored, machine-local inputs: a linked worktree reads the main checkout's.
PALETTE = (local_input("reference/snaphak_info/alldecls") / "snappropertyinspector_speakerdecl"
           / "2dspeakerdeclinspector.decl")
OUT_DIR = HERE / "exported"
BIN_DIR = local_input("tools/sound/bin")

# banks likeliest to embed the SnapMap instrument/percussion/synth wems
CANDIDATE_BANKS = ["doom_snapmaps.bnk", "doom_dlc1_sfx.bnk", "doom_dlc2_sfx.bnk",
                   "doom_dlc3_sfx.bnk", "doom_initial.bnk", "doom_effects.bnk"]

_FILE = re.compile(r'<File Id="(\d+)"[^>]*>\s*<ShortName>([^<]+)</ShortName>', re.I)
_ITEM = re.compile(r'sound\s*=\s*"([^"]+)";\s*text\s*=\s*"([^"]+)";\s*desc\s*=\s*"[^"]*";\s*category\s*=\s*"([^"]+)";', re.S)


def _norm(s):
    s = re.sub(r'^play_', '', s.lower())
    s = Path(s.replace('\\', '/')).name
    s = re.sub(r'\.wav$', '', s)
    return re.sub(r'[^a-z0-9]', '', s)


def _doom_install():
    m = re.search(r'\$DOOM_INSTALL\s*=\s*"([^"]+)"', local_paths_file().read_text(encoding="utf-8", errors="replace"))
    if not m:
        raise SystemExit("no $DOOM_INSTALL in " + str(local_paths_file()))
    return Path(m.group(1))


def _banks_dir():
    return _doom_install() / "base" / "sound" / "soundbanks" / "pc"


def _xml():
    return _banks_dir() / "soundbanksinfo.xml"


# ---- locator: name -> wem-id (from soundbanksinfo.xml ShortNames) ----
_INDEX = None
def file_index():
    global _INDEX
    if _INDEX is None:
        txt = _xml().read_text(encoding="utf-8", errors="replace")
        _INDEX = {}
        for wem_id, short in _FILE.findall(txt):
            _INDEX.setdefault(_norm(short), (int(wem_id), short))
    return _INDEX


def locate(decl):
    hit = file_index().get(_norm(decl))
    return {"wem_id": hit[0], "source": hit[1]} if hit else None


def palette_category(cat):
    txt = PALETTE.read_text(encoding="utf-8", errors="replace")
    out = []
    for snd, _text, c in _ITEM.findall(txt):
        if c.replace("#str_snap_3dsnd_", "").replace("_title", "") == cat:
            out.append(snd)
    return out


# ---- wem extraction: parse .bnk DIDX (id->offset/size) + DATA chunk ----
def _parse_bnk(path):
    """-> ({wem_id: (offset, size)}, data_chunk_file_pos)."""
    didx, data_pos = {}, None
    with open(path, "rb") as f:
        while True:
            hdr = f.read(8)
            if len(hdr) < 8:
                break
            tag, size = hdr[:4], struct.unpack("<I", hdr[4:8])[0]
            pos = f.tell()
            if tag == b"DIDX":
                buf = f.read(size)
                for i in range(0, size, 12):
                    wid, off, sz = struct.unpack("<III", buf[i:i + 12])
                    didx[wid] = (off, sz)
            else:
                if tag == b"DATA":
                    data_pos = pos
                f.seek(size, 1)
    return didx, data_pos


_BANK_IDX = None
def bank_index():
    """wem_id -> bank_path, scanning candidate banks' DIDX once."""
    global _BANK_IDX
    if _BANK_IDX is None:
        _BANK_IDX = {}
        bd = _banks_dir()
        for name in CANDIDATE_BANKS:
            p = bd / name
            if not p.exists():
                continue
            didx, _ = _parse_bnk(p)
            for wid in didx:
                _BANK_IDX.setdefault(wid, p)
    return _BANK_IDX


def extract_wem(wem_id):
    """-> wem bytes (from whichever candidate bank embeds it), or None."""
    bank = bank_index().get(wem_id)
    if not bank:
        return None
    didx, data_pos = _parse_bnk(bank)
    off, sz = didx[wem_id]
    with open(bank, "rb") as f:
        f.seek(data_pos + off)
        return f.read(sz), bank.name


def find_vgmstream():
    cand = os.environ.get("VGMSTREAM")
    if cand and Path(cand).exists():
        return cand
    for name in ("vgmstream-cli.exe", "vgmstream-cli"):
        p = BIN_DIR / name
        if p.exists():
            return str(p)
    return None


def decode_to_wav(wem_bytes, out_wav, vgm):
    with tempfile.NamedTemporaryFile(suffix=".wem", delete=False) as tf:
        tf.write(wem_bytes)
        wem_path = tf.name
    try:
        r = subprocess.run([vgm, "-o", str(out_wav), wem_path],
                           capture_output=True, text=True, timeout=60)
        if r.returncode != 0 or not Path(out_wav).exists():
            return False, (r.stderr or r.stdout)[:200]
        return True, None
    finally:
        os.unlink(wem_path)


def convert(src_wav, out_base, formats):
    import soundfile as sf
    data, sr = sf.read(src_wav)
    SUB = {"mp3": "MPEG_LAYER_III", "ogg": "VORBIS", "flac": "PCM_16", "wav": "PCM_16"}
    out = []
    for fmt in formats:
        dst = Path(str(out_base) + "." + fmt)
        sf.write(str(dst), data, sr, format=fmt.upper(), subtype=SUB.get(fmt))
        out.append(dst)
    return out


def export_one(decl, formats, vgm, quiet=False):
    loc = locate(decl)
    if not loc:
        if not quiet:
            print("  {:40} no wem-id match".format(decl))
        return None
    res = extract_wem(loc["wem_id"])
    if not res:
        if not quiet:
            print("  {:40} wem {} not in candidate banks".format(decl, loc["wem_id"]))
        return None
    wem_bytes, bank = res
    OUT_DIR.mkdir(exist_ok=True)
    tmp_wav = OUT_DIR / (decl + ".decoded.wav")
    ok, err = decode_to_wav(wem_bytes, tmp_wav, vgm)
    if not ok:
        if not quiet:
            print("  {:40} vgmstream failed: {}".format(decl, err))
        return None
    outs = convert(str(tmp_wav), OUT_DIR / decl, formats)
    if "wav" not in formats:
        tmp_wav.unlink(missing_ok=True)
    if not quiet:
        print("  {:40} <- {:22} -> {}".format(decl, bank, ", ".join(p.name for p in outs)))
    return outs


def selftest():
    import numpy as np, soundfile as sf
    OUT_DIR.mkdir(exist_ok=True)
    sr = 44100
    t = np.linspace(0, 1.0, sr, endpoint=False)
    sf.write(str(OUT_DIR / "_selftest_440.wav"), (0.3 * np.sin(2 * np.pi * 440 * t)).astype("float32"), sr)
    for p in convert(str(OUT_DIR / "_selftest_440.wav"), OUT_DIR / "_selftest_440", ["wav", "mp3", "ogg", "flac"]):
        print("   {:5} {:>8} bytes".format(p.suffix[1:], p.stat().st_size))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name", nargs="?", help="decl/event to export")
    ap.add_argument("--category", help="export a whole palette category (e.g. ins_percussion)")
    ap.add_argument("--formats", default="wav,mp3,ogg")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--locate", action="store_true")
    args = ap.parse_args(argv)
    formats = [f.strip() for f in args.formats.split(",") if f.strip()]

    if args.selftest:
        return selftest()
    if args.locate and args.name:
        loc = locate(args.name)
        print("{} -> {}".format(args.name, loc) if loc else "no match for " + args.name)
        return 0 if loc else 1

    vgm = find_vgmstream()
    if not vgm:
        print("vgmstream-cli not found (put it in {} or set $VGMSTREAM)".format(BIN_DIR))
        return 3

    if args.category:
        decls = palette_category(args.category)
        if not decls:
            print("no category " + args.category); return 2
        print("exporting {} ({} sounds) -> {} as {}".format(args.category, len(decls), OUT_DIR, formats))
        ok = sum(1 for d in decls if export_one(d, formats, vgm))
        print("done: {}/{} exported".format(ok, len(decls)))
        return 0
    if args.name:
        return 0 if export_one(args.name, formats, vgm) else 1
    ap.print_help(); return 2


if __name__ == "__main__":
    sys.exit(main())
