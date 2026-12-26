# Pure-Python procedural PNG proxy generator for TrenchBroom DOOM2016_SnapmapPlus.
# Produces Icon.png (64x64) and 256x256 tools/*.png utility textures using stdlib struct + zlib.

import argparse
import os
import shutil
import struct
import zlib

PNG_SIG = b"\x89PNG\r\n\x1a\n"

TOOL_SPECS = [
    ("caulk",              (225, 70, 165),  (175, 45, 125),  220, False),
    ("nodraw",             (125, 130, 140), (85, 90, 98),    190, False),
    ("clip_solid",         (55, 130, 235),  (35, 95, 185),   185, True),
    ("clip_shoot_through", (240, 165, 30),  (190, 120, 18),  185, True),
    ("clip_monster",       (165, 75, 235),  (120, 50, 180),  185, True),
    ("floor_support",      (45, 195, 105),  (30, 145, 75),   195, False),
    ("sky",                (70, 175, 245),  (45, 135, 205),  255, False),
    ("trigger_flight",     (60, 205, 235),  (35, 155, 185),  170, True),
    ("sound_zone",         (235, 130, 45),  (185, 95, 25),   175, True),
]


def _png_chunk(tag: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)


def write_rgba_png(path: str, width: int, height: int, scanlines: bytes) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(scanlines, level=6)
    with open(path, "wb") as fh:
        fh.write(PNG_SIG)
        fh.write(_png_chunk(b"IHDR", ihdr))
        fh.write(_png_chunk(b"IDAT", idat))
        fh.write(_png_chunk(b"IEND", b""))


def generate_icon(path: str) -> None:
    w, h = 64, 64
    rows = bytearray()
    for y in range(h):
        rows.append(0)
        for x in range(w):
            dx, dy = x - 32, y - 32
            d2 = dx * dx + dy * dy
            if d2 > 900:
                rows.extend((0, 0, 0, 0))
            elif d2 >= 625:
                rows.extend((235, 92, 36, 255))
            else:
                rows.extend((32, 36, 44, 255))
    write_rgba_png(path, w, h, bytes(rows))


def generate_tool_png(path: str, c1, c2, alpha: int, stripes: bool) -> None:
    w, h = 256, 256
    rows = bytearray()
    for y in range(h):
        rows.append(0)
        for x in range(w):
            border = x < 6 or x >= w - 6 or y < 6 or y >= h - 6
            grid = (x % 64) == 0 or (y % 64) == 0
            chk = (((x // 32) + (y // 32)) & 1) == 0
            r, g, b = c1 if chk else c2
            if stripes and (((x + y) // 16) % 2 == 0):
                r = min(255, r + 28)
                g = min(255, g + 28)
                b = min(255, b + 28)
            if border or grid:
                r = min(255, c1[0] + 55)
                g = min(255, c1[1] + 55)
                b = min(255, c1[2] + 55)
            rows.extend((r, g, b, 255 if border else alpha))
    write_rgba_png(path, w, h, bytes(rows))


def stage_trenchbroom_dir(target_dir: str) -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    os.makedirs(target_dir, exist_ok=True)
    for fname in ("GameConfig.cfg", "SnapmapPlus.fgd", "README.md"):
        src = os.path.join(here, fname)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(target_dir, fname))

    generate_icon(os.path.join(target_dir, "Icon.png"))
    tools_a = os.path.join(target_dir, "tools")
    tools_b = os.path.join(target_dir, "textures", "tools")
    os.makedirs(tools_a, exist_ok=True)
    os.makedirs(tools_b, exist_ok=True)

    for name, c1, c2, alpha, stripes in TOOL_SPECS:
        p1 = os.path.join(tools_a, f"{name}.png")
        p2 = os.path.join(tools_b, f"{name}.png")
        generate_tool_png(p1, c1, c2, alpha, stripes)
        shutil.copy2(p1, p2)


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate procedural TrenchBroom DOOM 2016 proxy PNGs")
    ap.add_argument("--target-dir", default="", help="Destination TrenchBroom game config directory")
    args = ap.parse_args()
    target = args.target_dir
    if not target:
        appdata = os.environ.get("APPDATA", "")
        if not appdata:
            raise SystemExit("APPDATA is unset; pass --target-dir")
        target = os.path.join(appdata, "TrenchBroom", "games", "DOOM2016_SnapmapPlus")
    stage_trenchbroom_dir(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
