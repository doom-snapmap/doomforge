# Stage TrenchBroom DOOM2016_SnapmapPlus GameConfig, FGD, Icon.png, and 256x256
# procedural tools/*.png proxy textures with zero committed binary PNG files in Git.
# Pure 7-bit ASCII for Windows PowerShell 5.1.
param(
    [string]$TargetDir = ""
)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not $TargetDir) {
    if (-not $env:APPDATA) {
        throw "APPDATA is not set and -TargetDir was not provided."
    }
    $TargetDir = Join-Path $env:APPDATA "TrenchBroom\games\DOOM2016_SnapmapPlus"
}

if (-not ("DoomforgeTbPngGen" -as [type])) {
    Add-Type -Language CSharp -TypeDefinition @"
using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Text;

public static class DoomforgeTbPngGen
{
    private static readonly uint[] CrcTable = BuildCrcTable();
    private static readonly Dictionary<char, byte[]> Font5x7 = BuildFont();

    private static uint[] BuildCrcTable()
    {
        uint[] t = new uint[256];
        for (uint n = 0; n < 256; n++)
        {
            uint c = n;
            for (int k = 0; k < 8; k++)
                c = ((c & 1) != 0) ? (0xEDB88320u ^ (c >> 1)) : (c >> 1);
            t[n] = c;
        }
        return t;
    }

    private static uint Crc32(byte[] typeBytes, byte[] data, int len)
    {
        uint c = 0xFFFFFFFFu;
        for (int i = 0; i < typeBytes.Length; i++)
            c = CrcTable[(c ^ typeBytes[i]) & 0xFF] ^ (c >> 8);
        for (int i = 0; i < len; i++)
            c = CrcTable[(c ^ data[i]) & 0xFF] ^ (c >> 8);
        return c ^ 0xFFFFFFFFu;
    }

    private static uint Adler32(byte[] data, int len)
    {
        uint s1 = 1u, s2 = 0u;
        int idx = 0;
        while (idx < len)
        {
            int n = Math.Min(5552, len - idx);
            for (int i = 0; i < n; i++)
            {
                s1 += data[idx++];
                s2 += s1;
            }
            s1 %= 65521u;
            s2 %= 65521u;
        }
        return (s2 << 16) | s1;
    }

    private static void WriteU32BE(Stream s, uint v)
    {
        s.WriteByte((byte)((v >> 24) & 0xFF));
        s.WriteByte((byte)((v >> 16) & 0xFF));
        s.WriteByte((byte)((v >> 8) & 0xFF));
        s.WriteByte((byte)(v & 0xFF));
    }

    private static void WriteChunk(Stream s, string type, byte[] data, int len)
    {
        byte[] tb = Encoding.ASCII.GetBytes(type);
        WriteU32BE(s, (uint)len);
        s.Write(tb, 0, 4);
        if (len > 0) s.Write(data, 0, len);
        WriteU32BE(s, Crc32(tb, data, len));
    }

    public static void SaveRgbaPng(string path, int w, int h, byte[] rgba)
    {
        string dir = Path.GetDirectoryName(path);
        if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);

        int stride = w * 4;
        byte[] raw = new byte[h * (1 + stride)];
        for (int y = 0; y < h; y++)
        {
            int dstOff = y * (1 + stride);
            raw[dstOff] = 0; // filter: None
            Buffer.BlockCopy(rgba, y * stride, raw, dstOff + 1, stride);
        }

        byte[] idat;
        using (MemoryStream zms = new MemoryStream())
        {
            zms.WriteByte(0x78);
            zms.WriteByte(0x9C);
            using (DeflateStream ds = new DeflateStream(zms, CompressionLevel.Fastest, true))
            {
                ds.Write(raw, 0, raw.Length);
            }
            WriteU32BE(zms, Adler32(raw, raw.Length));
            idat = zms.ToArray();
        }

        using (FileStream fs = new FileStream(path, FileMode.Create, FileAccess.Write, FileShare.None))
        {
            byte[] sig = new byte[] { 0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A };
            fs.Write(sig, 0, 8);

            byte[] ihdr = new byte[13];
            ihdr[0] = (byte)((w >> 24) & 0xFF);
            ihdr[1] = (byte)((w >> 16) & 0xFF);
            ihdr[2] = (byte)((w >> 8) & 0xFF);
            ihdr[3] = (byte)(w & 0xFF);
            ihdr[4] = (byte)((h >> 24) & 0xFF);
            ihdr[5] = (byte)((h >> 16) & 0xFF);
            ihdr[6] = (byte)((h >> 8) & 0xFF);
            ihdr[7] = (byte)(h & 0xFF);
            ihdr[8] = 8;  // 8-bit
            ihdr[9] = 6;  // RGBA
            ihdr[10] = 0;
            ihdr[11] = 0;
            ihdr[12] = 0;
            WriteChunk(fs, "IHDR", ihdr, 13);
            WriteChunk(fs, "IDAT", idat, idat.Length);
            WriteChunk(fs, "IEND", new byte[0], 0);
        }
    }

    private static Dictionary<char, byte[]> BuildFont()
    {
        var d = new Dictionary<char, byte[]>();
        d[' '] = new byte[] { 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 };
        d['0'] = new byte[] { 0x0E, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0E };
        d['1'] = new byte[] { 0x04, 0x0C, 0x04, 0x04, 0x04, 0x04, 0x0E };
        d['4'] = new byte[] { 0x02, 0x06, 0x0A, 0x12, 0x1F, 0x02, 0x02 };
        d['8'] = new byte[] { 0x0E, 0x11, 0x11, 0x0E, 0x11, 0x11, 0x0E };
        d['A'] = new byte[] { 0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11 };
        d['C'] = new byte[] { 0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E };
        d['D'] = new byte[] { 0x1E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x1E };
        d['E'] = new byte[] { 0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F };
        d['F'] = new byte[] { 0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10 };
        d['G'] = new byte[] { 0x0E, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0F };
        d['H'] = new byte[] { 0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11 };
        d['I'] = new byte[] { 0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E };
        d['K'] = new byte[] { 0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11 };
        d['L'] = new byte[] { 0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F };
        d['M'] = new byte[] { 0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11 };
        d['N'] = new byte[] { 0x11, 0x19, 0x15, 0x13, 0x11, 0x11, 0x11 };
        d['O'] = new byte[] { 0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E };
        d['P'] = new byte[] { 0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10 };
        d['R'] = new byte[] { 0x1E, 0x11, 0x11, 0x1E, 0x14, 0x12, 0x11 };
        d['S'] = new byte[] { 0x0F, 0x10, 0x10, 0x0E, 0x01, 0x01, 0x1E };
        d['T'] = new byte[] { 0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04 };
        d['U'] = new byte[] { 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E };
        d['W'] = new byte[] { 0x11, 0x11, 0x11, 0x15, 0x15, 0x1B, 0x11 };
        d['X'] = new byte[] { 0x11, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x11 };
        d['Y'] = new byte[] { 0x11, 0x11, 0x0A, 0x04, 0x04, 0x04, 0x04 };
        d['Z'] = new byte[] { 0x1F, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1F };
        return d;
    }

    private static void DrawLabel(byte[] rgba, int w, int h, string text, int cy, int scale, byte r, byte g, byte b)
    {
        if (string.IsNullOrEmpty(text)) return;
        int charW = 6 * scale;
        int totalW = text.Length * charW - scale;
        int startX = (w - totalW) / 2;
        int startY = cy - (7 * scale) / 2;

        for (int idx = 0; idx < text.Length; idx++)
        {
            char ch = char.ToUpperInvariant(text[idx]);
            byte[] rows;
            if (!Font5x7.TryGetValue(ch, out rows)) rows = Font5x7[' '];
            int bx = startX + idx * charW;
            for (int ry = 0; ry < 7; ry++)
            {
                byte bits = rows[ry];
                for (int rx = 0; rx < 5; rx++)
                {
                    if (((bits >> (4 - rx)) & 1) == 0) continue;
                    for (int sy = 0; sy < scale; sy++)
                    {
                        int py = startY + ry * scale + sy;
                        if (py < 0 || py >= h) continue;
                        for (int sx = 0; sx < scale; sx++)
                        {
                            int px = bx + rx * scale + sx;
                            if (px < 0 || px >= w) continue;
                            int off = (py * w + px) * 4;
                            rgba[off] = r;
                            rgba[off + 1] = g;
                            rgba[off + 2] = b;
                            rgba[off + 3] = 255;
                        }
                    }
                }
            }
        }
    }

    public static void GenerateToolProxy(string path, byte r1, byte g1, byte b1, byte r2, byte g2, byte b2,
                                         byte alpha, bool stripes, string line1, string line2)
    {
        const int W = 256;
        const int H = 256;
        byte[] rgba = new byte[W * H * 4];

        for (int y = 0; y < H; y++)
        {
            for (int x = 0; x < W; x++)
            {
                bool border = (x < 6 || x >= W - 6 || y < 6 || y >= H - 6);
                bool grid = ((x % 64) == 0 || (y % 64) == 0);
                bool check = (((x / 32) + (y / 32)) & 1) == 0;
                bool diag = stripes && (((x + y) / 16) % 2 == 0);

                byte cr = check ? r1 : r2;
                byte cg = check ? g1 : g2;
                byte cb = check ? b1 : b2;
                if (diag)
                {
                    cr = (byte)Math.Min(255, cr + 28);
                    cg = (byte)Math.Min(255, cg + 28);
                    cb = (byte)Math.Min(255, cb + 28);
                }
                if (border || grid)
                {
                    cr = (byte)Math.Min(255, (int)r1 + 55);
                    cg = (byte)Math.Min(255, (int)g1 + 55);
                    cb = (byte)Math.Min(255, (int)b1 + 55);
                }
                int off = (y * W + x) * 4;
                rgba[off] = cr;
                rgba[off + 1] = cg;
                rgba[off + 2] = cb;
                rgba[off + 3] = border ? (byte)255 : alpha;
            }
        }

        // Dark translucent banner behind text so labels read crisply in TrenchBroom
        for (int y = 92; y < 164; y++)
        {
            for (int x = 14; x < W - 14; x++)
            {
                int off = (y * W + x) * 4;
                rgba[off] = (byte)(rgba[off] / 3);
                rgba[off + 1] = (byte)(rgba[off + 1] / 3);
                rgba[off + 2] = (byte)(rgba[off + 2] / 3);
                rgba[off + 3] = 245;
            }
        }

        DrawLabel(rgba, W, H, line1, string.IsNullOrEmpty(line2) ? 128 : 112, 3, 255, 255, 255);
        if (!string.IsNullOrEmpty(line2))
            DrawLabel(rgba, W, H, line2, 144, 2, 235, 240, 245);

        SaveRgbaPng(path, W, H, rgba);
    }

    public static void GenerateGameIcon(string path)
    {
        const int W = 64;
        const int H = 64;
        byte[] rgba = new byte[W * H * 4];
        for (int y = 0; y < H; y++)
        {
            for (int x = 0; x < W; x++)
            {
                int off = (y * W + x) * 4;
                int dx = x - 32, dy = y - 32;
                int d2 = dx * dx + dy * dy;
                if (d2 > 30 * 30)
                {
                    rgba[off + 3] = 0;
                    continue;
                }
                bool ring = d2 >= 25 * 25;
                rgba[off] = ring ? (byte)235 : (byte)32;
                rgba[off + 1] = ring ? (byte)92 : (byte)36;
                rgba[off + 2] = ring ? (byte)36 : (byte)44;
                rgba[off + 3] = 255;
            }
        }
        DrawLabel(rgba, W, H, "DF", 32, 3, 255, 130, 50);
        SaveRgbaPng(path, W, H, rgba);
    }
}
"@
}

New-Item -ItemType Directory -Force $TargetDir | Out-Null

foreach ($name in @("GameConfig.cfg", "SnapmapPlus.fgd", "README.md")) {
    $src = Join-Path $here $name
    if (Test-Path $src) {
        Copy-Item -LiteralPath $src -Destination (Join-Path $TargetDir $name) -Force
    }
}

$iconPath = Join-Path $TargetDir "Icon.png"
[DoomforgeTbPngGen]::GenerateGameIcon($iconPath)

$specs = @(
    @{ Name = "caulk";              R1 = 225; G1 = 70;  B1 = 165; R2 = 175; G2 = 45;  B2 = 125; A = 220; S = $false; L1 = "CAULK";       L2 = "SOLID 0X01" },
    @{ Name = "nodraw";             R1 = 125; G1 = 130; B1 = 140; R2 = 85;  G2 = 90;  B2 = 98;  A = 190; S = $false; L1 = "NODRAW";      L2 = "NO COLLIDE" },
    @{ Name = "clip_solid";         R1 = 55;  G1 = 130; B1 = 235; R2 = 35;  G2 = 95;  B2 = 185; A = 185; S = $true;  L1 = "CLIP SOLID";  L2 = "MASK 0X01" },
    @{ Name = "clip_shoot_through"; R1 = 240; G1 = 165; B1 = 30;  R2 = 190; G2 = 120; B2 = 18;  A = 185; S = $true;  L1 = "SHOOT THRU";  L2 = "CLIP 0X18" },
    @{ Name = "clip_monster";       R1 = 165; G1 = 75;  B1 = 235; R2 = 120; G2 = 50;  B2 = 180; A = 185; S = $true;  L1 = "MONSTER";     L2 = "CLIP 0X10" },
    @{ Name = "floor_support";      R1 = 45;  G1 = 195; B1 = 105; R2 = 30;  G2 = 145; B2 = 75;  A = 195; S = $false; L1 = "FLOOR";       L2 = "SUPPORT" },
    @{ Name = "sky";                R1 = 70;  G1 = 175; B1 = 245; R2 = 45;  G2 = 135; B2 = 205; A = 255; S = $false; L1 = "SKY";         L2 = "CUBEMAP" },
    @{ Name = "trigger_flight";     R1 = 60;  G1 = 205; B1 = 235; R2 = 35;  G2 = 155; B2 = 185; A = 170; S = $true;  L1 = "FLIGHT";      L2 = "MASK 0X4000" },
    @{ Name = "sound_zone";         R1 = 235; G1 = 130; B1 = 45;  R2 = 185; G2 = 95;  B2 = 25;  A = 175; S = $true;  L1 = "SOUND ZONE";  L2 = "SND SBSP" }
)

$toolsDirect = Join-Path $TargetDir "tools"
$toolsTexRoot = Join-Path $TargetDir "textures\tools"
New-Item -ItemType Directory -Force $toolsDirect | Out-Null
New-Item -ItemType Directory -Force $toolsTexRoot | Out-Null

foreach ($sp in $specs) {
    $out1 = Join-Path $toolsDirect "$($sp.Name).png"
    $out2 = Join-Path $toolsTexRoot "$($sp.Name).png"
    [DoomforgeTbPngGen]::GenerateToolProxy(
        $out1,
        [byte]$sp.R1, [byte]$sp.G1, [byte]$sp.B1,
        [byte]$sp.R2, [byte]$sp.G2, [byte]$sp.B2,
        [byte]$sp.A, [bool]$sp.S, $sp.L1, $sp.L2
    )
    Copy-Item -LiteralPath $out1 -Destination $out2 -Force
}

Write-Host "[trenchbroom] Staged DOOM2016_SnapmapPlus game config and 9 procedural 256x256 tool PNGs into $TargetDir"
