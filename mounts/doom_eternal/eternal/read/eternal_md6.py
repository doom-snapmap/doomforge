"""DOOM Eternal (idTech7) md6 extraction toolkit.

Self-contained keeper promoted from the eternal-tyrant-extraction campaign
(chronicle: docs/history/chronicles/2026-07-18-eternal-tyrant-extraction.md;
truth: docs/truth/codec/eternal-md6-format-delta.md). Ports of the open-source
SAMUEL (github.com/brongo/SAMUEL), verified byte-exact against real extracted samples.

Given an md6mesh resource name, resolves + Oodle-Kraken-decompresses its LOD0
geometry from Eternal's .resources + .streamdb; also parses .md6skl skeletons.
This is the INPUT side of an idTech7 -> idTech6 (DOOM 2016) enemy-asset converter.

Paths ($ETERNAL_INSTALL) come from .re-discipline/local-paths.md -- never hardcoded.

CLI:
  python tools/re/eternal_md6.py mesh <md6mesh-name>   # extract + probe LOD0
  python tools/re/eternal_md6.py skl  <path-to-.md6skl> # parse a skeleton
  python tools/re/eternal_md6.py verify                 # 255/255 model-resolve self-test
"""
import ctypes
import glob
import os
import struct
import sys


# ---------------------------------------------------------------- paths
def find_repo_root(start):
    d = os.path.abspath(start)
    while True:
        if os.path.isfile(os.path.join(d, ".re-discipline", "local-paths.md")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            raise RuntimeError("could not find .re-discipline/local-paths.md above %s" % start)
        d = parent


def _local_paths_file():
    """The machine-local path map: the checkout's own, else the main checkout's (a linked git worktree has none of
    its own; tools/checkout.py), else the first one found walking up from this file."""
    try:
        from mounts.sdk.core.checkout import local_paths_file
    except ImportError:
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        try:
            from mounts.sdk.core.checkout import local_paths_file
        except ImportError:
            local_paths_file = None
    if local_paths_file is not None:
        found = str(local_paths_file())
        if os.path.isfile(found):
            return found
    root = find_repo_root(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, ".re-discipline", "local-paths.md")


def read_paths():
    vals = {}
    with open(_local_paths_file(), encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("$") and "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip().strip('"')
    for k, v in list(vals.items()):
        for k2, v2 in vals.items():
            if k2 in v and k2 != k:
                v = v.replace(k2, v2)
        vals[k] = v
    return vals


# ---------------------------------------------------------------- streamdb hash + container
def _endian_swap(v):
    return int.from_bytes(v.to_bytes(8, "little"), "big")


def calculate_streamdb_index(resource_id, mip_count=-6):
    """SAMUEL ResourceFileReader::CalculateStreamDBIndex. mip_count=-6 for models."""
    resource_id = _endian_swap(resource_id)
    hx = list("%016x" % resource_id)
    for i in range(0, 16, 2):
        hx[i], hx[i + 1] = hx[i + 1], hx[i]
    hx = [hx[-1]] + hx[:-1]
    for i in range(0, 16, 2):
        hx[i], hx[i + 1] = hx[i + 1], hx[i]
    hx[1] = ("%02x" % ((6 + mip_count) & 0xff))[1]
    return _endian_swap(int("".join(hx), 16))


class StreamDBFile:
    """.streamdb index. NB: SAMUEL does NO magic validation (the 0x50A5C2292EF3C761
    in its header is the big-endian textual form; the on-disk LE u64 is 0x61C7F32E29C2A550)."""

    def __init__(self, path):
        self.path = path
        with open(path, "rb") as f:
            magic, _ds, _p0, _p1, _p2, n, _flags = struct.unpack("<QIIIIII", f.read(0x20))
            self.num_entries = n
            self.entries = [struct.unpack("<QII", f.read(0x10)) for _ in range(n)]

    def locate(self, file_id, comp_size):
        for i, (fid, off16, cs) in enumerate(self.entries):
            if fid == file_id and comp_size == cs:
                return self.entries[i]
            if fid == file_id and comp_size < cs and i + 1 < self.num_entries \
                    and comp_size == self.entries[i + 1][2]:
                return self.entries[i + 1]
        return None

    def get_chunk(self, entry):
        with open(self.path, "rb") as f:
            f.seek(entry[1] * 16)
            return f.read(entry[2])


# ---------------------------------------------------------------- .resources index
def parse_resources_index(path):
    """Yield (name, type, entry). Port of SAMUEL ResourceFile.cpp + ResourceFileReader.cpp:83-84."""
    import mmap

    # Only the directory is read. Pulling every texture and stream into RAM
    # for every member of a pack repeatedly reads the entire installation.
    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        yield from _resource_directory(data)


def _resource_directory(data):
    num_entries = struct.unpack_from("<I", data, 0x20)[0]
    num_dep_idx = struct.unpack_from("<I", data, 0x28)[0]
    num_path_idx = struct.unpack_from("<I", data, 0x2C)[0]
    addr_dep_entries = struct.unpack_from("<Q", data, 0x58)[0]
    addr_dep_idx = struct.unpack_from("<Q", data, 0x60)[0]
    entries = []
    for i in range(num_entries):
        off = 0x7C + i * 0x90
        entries.append({
            "tuple_index": struct.unpack_from("<Q", data, off + 0x20)[0],
            "data_offset": struct.unpack_from("<Q", data, off + 0x38)[0],
            "data_size": struct.unpack_from("<Q", data, off + 0x40)[0],
            "data_size_unc": struct.unpack_from("<Q", data, off + 0x48)[0],
            "stream_hash": struct.unpack_from("<Q", data, off + 0x60)[0],
            "version": struct.unpack_from("<I", data, off + 0x68)[0],
            "compression": struct.unpack_from("<H", data, off + 0x70)[0],
        })
    spos = 0x7C + num_entries * 0x90
    (num_strings,) = struct.unpack_from("<Q", data, spos)
    str_off = list(struct.unpack_from("<%dQ" % num_strings, data, spos + 8))
    str_base = spos + 8 + 8 * num_strings
    str_off.append(addr_dep_entries - str_base)
    strings = [data[str_base + str_off[i]:str_base + str_off[i + 1]].split(b"\x00", 1)[0]
               .decode("utf-8", "replace") for i in range(num_strings)]
    path_idx = struct.unpack_from("<%dQ" % num_path_idx, data, addr_dep_idx + num_dep_idx * 4)
    for e in entries:
        ti = e["tuple_index"]
        yield strings[path_idx[ti + 1]], strings[path_idx[ti]], e


# ---------------------------------------------------------------- Oodle
_OODLE = None


def oodle_decompress(chunk, decomp_size, eternal=None):
    global _OODLE
    if _OODLE is None:
        eternal = eternal or read_paths()["$ETERNAL_INSTALL"]
        _OODLE = ctypes.CDLL(os.path.join(eternal, "oo2core_8_win64.dll"))
        _OODLE.OodleLZ_Decompress.restype = ctypes.c_int64
        _OODLE.OodleLZ_Decompress.argtypes = [ctypes.c_char_p, ctypes.c_int64,
                                              ctypes.c_char_p, ctypes.c_int64] + [ctypes.c_int64] * 10
    out = ctypes.create_string_buffer(decomp_size + 64)
    n = _OODLE.OodleLZ_Decompress(chunk, len(chunk), out, decomp_size, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    assert n == decomp_size, "oodle %d != %d" % (n, decomp_size)
    return out.raw[:n]


# ---------------------------------------------------------------- md6mesh stub + geometry
def parse_mesh_stub(buf):
    """Port of SAMUEL MD6_HEADER::ReadBinaryHeader (the .resources-side stub)."""
    o = 0
    sl = struct.unpack_from("<I", buf, o)[0]; o += 4
    skl = buf[o:o + sl].decode("utf-8", "replace"); o += sl
    bounds = struct.unpack_from("<6f", buf, o); o += 24 + 1 + 4
    nb = struct.unpack_from("<H", buf, o)[0]; o += 2
    bone_numbers = list(buf[o:o + nb]); o += nb
    o += 24 + 8
    uf7, uf8 = struct.unpack_from("<2f", buf, o); o += 8 + 48
    short = (uf7 == 0.0 and uf8 == 0.0)
    nm = struct.unpack_from("<I", buf, o)[0]; o += 4
    meshes = []
    for _ in range(nm):
        ml = struct.unpack_from("<I", buf, o)[0]; o += 4
        mname = buf[o:o + ml].decode("utf-8", "replace"); o += ml
        matl = struct.unpack_from("<I", buf, o)[0]; o += 4
        mat = buf[o:o + matl].decode("utf-8", "replace"); o += matl
        # per-mesh JOINT WINDOW (tyrant-model-distortion, 2026-07-21): inside the
        # 21B block, bytes [9:13]/[13:17] = u32 LE jointOffset/numJoints. The
        # stream's blendIndex bytes are WINDOW-LOCAL slots; skeleton joint =
        # index i with bone_numbers[i] == jointOffset + raw_byte (bone_numbers
        # maps skeleton-joint -> global slot; a duplicate-free permutation).
        # Verified: numJoints == max(raw byte)+1 on 30/30 tyrant meshes.
        joint_offset, num_joints = struct.unpack_from("<II", buf, o + 9)
        o += 21
        lods = []
        for _j in range(1 if short else 3):
            _p, nv, nf = struct.unpack_from("<III", buf, o); o += 12
            meta = struct.unpack_from("<13f", buf, o); o += 52
            f1, f2 = struct.unpack_from("<2H", buf, o); o += 4 + 8
            lods.append({"nverts": nv, "nfaces": nf, "bounds": meta[0:6], "voff": meta[6:9],
                         "vscale": meta[9], "uvoff": meta[10:12], "uvscale": meta[12],
                         "flags1": f1, "flags2": f2})
            if short:
                o += 8
        o += 13
        meshes.append({"name": mname, "material": mat, "lods": lods,
                       "joint_offset": joint_offset, "num_joints": num_joints})
    per = 12 + 36 + 16
    off = (len(buf) - per * 5) - 4
    num_streams = struct.unpack_from("<I", buf, off)[0]; off += 4
    stream_data = []
    for _ in range(5):
        _v, _v2, dec, _no = struct.unpack_from("<HHII", buf, off); off += 12
        d = struct.unpack_from("<9I", buf, off); off += 36
        stream_data.append({"decomp": dec, "normal_off": d[5], "uv_off": d[6],
                            "color_off": d[7], "faces_off": d[8]})
    layout = [dict(zip(("comp_type", "decomp", "comp", "cum"),
              struct.unpack_from("<4I", buf, off + i * 16))) for i in range(5)]
    return {"skl": skl, "bounds": bounds, "bone_numbers": bone_numbers, "meshes": meshes,
            "num_streams": num_streams, "stream_data": stream_data, "layout": layout}


def _read_stub(res_path, e, eternal):
    with open(res_path, "rb") as f:
        f.seek(e["data_offset"])
        raw = f.read(e["data_size"])
    return raw if e["data_size"] == e["data_size_unc"] else oodle_decompress(raw, e["data_size_unc"], eternal)


def extract_lod0(md6mesh_name, eternal=None, resources="gameresources.resources"):
    """name -> (blob, meta). blob = raw decompressed LOD0 geometry; meta.stub/lod0/streamdb.
    Vertex layout (per docs/truth/codec/eternal-md6-format-delta.md): sections at
    meta['stub']['stream_data'][0] offsets = positions(8B u16xyz+pad) | normals+tangents(8B) |
    UV(4B u16) | blendIndices(4B) | faces(6B/tri). No weights stored (converter synthesizes)."""
    if eternal is None:
        eternal = read_paths()["$ETERNAL_INSTALL"]
    res_path = os.path.join(eternal, "base", resources)
    entry = next((e for n, t, e in parse_resources_index(res_path) if n == md6mesh_name), None)
    if entry is None:
        raise KeyError(md6mesh_name)
    stub = parse_mesh_stub(_read_stub(res_path, entry, eternal))
    lay0 = stub["layout"][0]
    fid = calculate_streamdb_index(entry["stream_hash"])
    for p in sorted(glob.glob(os.path.join(eternal, "base", "*.streamdb"))):
        sdb = StreamDBFile(p)
        got = sdb.locate(fid, lay0["comp"])
        if got:
            blob = oodle_decompress(sdb.get_chunk(got), lay0["decomp"], eternal)
            return blob, {"stub": stub, "lod0": stub["meshes"][0]["lods"][0],
                          "streamdb": os.path.basename(p), "file_id": fid}
    raise LookupError("streamdb entry not found for %s (FileID 0x%016x)" % (md6mesh_name, fid))


# ---------------------------------------------------------------- md6skl
def parse_skl(buf):
    """Parse an Eternal .md6skl against SPOILER_eternal_idlib.h idMD6SkelData (LE, headerless)."""
    (data_size,) = struct.unpack_from("<I", buf, 0)
    fields = ["size", "numJoints", "numUserChannels", "parentTblCrc", "basePoseOffset",
              "inverseBasePoseOffset", "parentTblOffset", "lastChildTblOffset",
              "jointHandleTblOffset", "userChannelHandleTblOffset"]
    vals, o = {}, 4
    for f in fields:
        (vals[f],) = struct.unpack_from("<H", buf, o); o += 2
    nj, nc = vals["numJoints"], vals["numUserChannels"]
    parents = struct.unpack_from("<%dh" % nj, buf, 4 + vals["parentTblOffset"])
    pos, names = 4 + data_size, []
    while pos + 4 <= len(buf) and len(names) < nj + nc + 4:
        (ln,) = struct.unpack_from("<I", buf, pos)
        if not (1 <= ln <= 200) or not all(32 <= c < 127 for c in buf[pos + 4:pos + 4 + ln]):
            break
        names.append(buf[pos + 4:pos + 4 + ln].decode()); pos += 4 + ln
    return {"data_size": data_size, "fields": vals, "parents": parents, "names": names}


# ---------------------------------------------------------------- CLI
def _cli():
    from collections import Counter
    mode = sys.argv[1] if len(sys.argv) > 1 else "verify"
    if mode == "mesh":
        blob, meta = extract_lod0(sys.argv[2])
        sd = meta["stub"]["stream_data"][0]
        nv = sd["normal_off"] // 8
        co, fo = sd["color_off"], sd["faces_off"]
        print("%s\n  streamdb=%s blob=%d totV=%d totF=%d meshes=%d skl=%s"
              % (sys.argv[2], meta["streamdb"], len(blob), nv, (len(blob) - fo) // 6,
                 len(meta["stub"]["meshes"]), meta["stub"]["skl"]))
        rigid = sum(1 for i in range(nv) if len(set(blob[co + i * 4:co + i * 4 + 4])) == 1)
        print("  blendIndices: %d distinct tuples; %d/%d rigid (single-bone)"
              % (len(Counter(blob[co + i * 4:co + i * 4 + 4] for i in range(nv))), rigid, nv))
    elif mode == "skl":
        s = parse_skl(open(sys.argv[2], "rb").read())
        print("%s: joints=%d userCh=%d names=%d root=%s"
              % (sys.argv[2], s["fields"]["numJoints"], s["fields"]["numUserChannels"],
                 len(s["names"]), s["names"][0] if s["names"] else "?"))
    else:  # verify
        eternal = read_paths()["$ETERNAL_INSTALL"]
        allids = set()
        for p in glob.glob(os.path.join(eternal, "base", "*.streamdb")):
            allids |= {e[0] for e in StreamDBFile(p).entries}
        res = os.path.join(eternal, "base", "gameresources.resources")
        n = present = 0
        for name, typ, e in parse_resources_index(res):
            if name.endswith(".md6mesh"):
                n += 1
                present += calculate_streamdb_index(e["stream_hash"]) in allids
        print("model-resolve self-test: %d/%d md6mesh FileIDs present in streamdbs" % (present, n))


if __name__ == "__main__":
    _cli()
