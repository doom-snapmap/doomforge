/* hdp.c -- the DOOM 2016 virtual-texture page plane codec ("HDP") on top of jxrlib.
 *
 * A stored plane stream is a JPEG XR codestream with the 8-byte "WMPHOTO" signature and the
 * 8-byte image header removed: it begins at the first image plane header. The engine's decoder
 * (Mega2PageDecode -> 0x141ae5a40 on Vulkan 13954591) supplies the image-header fields itself.
 * This file re-attaches an image header with those fixed fields and runs jxrlib unchanged, and
 * for encoding runs jxrlib's encoder and strips the same 16 bytes.
 *
 * Image header fields are parameters (hdp_hdr) so the exact engine values can be established by
 * comparison with the game's decoder; tools/vt/hdp.py pins the values that match.
 */
#include <stdlib.h>
#include <string.h>
#include "windowsmediaphoto.h"
#include "strcodec.h"

#define EXPORT __declspec(dllexport)

typedef struct hdp_hdr {
    int subversion;   /* 0, 1 (new scaling soft tiles) or 9 (hard tiles) */
    int overlap;      /* 0, 1, 2 */
    int rbswap;       /* image-header red/blue swap flag */
    int alpha;        /* interleaved alpha plane present */
    int cf;           /* source colour format (7 = CF_RGB) */
    int bd;           /* source bit depth (1 = BD_8) */
    int trimflex;     /* trim flexbits flag */
} hdp_hdr;

static void put_bits(unsigned char *b, int *pos, unsigned v, int n)
{
    int i;
    for (i = n - 1; i >= 0; --i) {
        if ((v >> i) & 1) b[*pos >> 3] |= (unsigned char)(0x80 >> (*pos & 7));
        ++*pos;
    }
}

/* 16 bytes: signature plus the image header for a w x h short-header spatial image. */
static void make_header(unsigned char *h, const hdp_hdr *p, int w, int hgt)
{
    int pos = 64;
    memset(h, 0, 16);
    memcpy(h, "WMPHOTO", 8);
    put_bits(h, &pos, 1, 4);                 /* codec version */
    put_bits(h, &pos, (unsigned)p->subversion, 4);
    put_bits(h, &pos, 0, 1);                 /* tiling */
    put_bits(h, &pos, 0, 1);                 /* spatial */
    put_bits(h, &pos, 0, 3);                 /* orientation */
    put_bits(h, &pos, 0, 1);                 /* index table */
    put_bits(h, &pos, (unsigned)p->overlap, 2);
    put_bits(h, &pos, 1, 1);                 /* short header */
    put_bits(h, &pos, 1, 1);                 /* long word */
    put_bits(h, &pos, 0, 1);                 /* windowing */
    put_bits(h, &pos, (unsigned)p->trimflex, 1);
    put_bits(h, &pos, 0, 1);                 /* tile stretch */
    put_bits(h, &pos, (unsigned)p->rbswap, 1);
    put_bits(h, &pos, 0, 1);                 /* reserved */
    put_bits(h, &pos, (unsigned)p->alpha, 1);
    put_bits(h, &pos, (unsigned)p->cf, 4);
    put_bits(h, &pos, (unsigned)p->bd, 4);
    put_bits(h, &pos, (unsigned)(w - 1), 16);
    put_bits(h, &pos, (unsigned)(hgt - 1), 16);
}

/* Decode one plane stream into w x h x 4 bytes (bRGB selects R,G,B,A rather than B,G,R,A order).
 * Returns 0 on success. */
EXPORT int hdp_decode(const unsigned char *stream, int len, const hdp_hdr *p, int w, int h, int bRGB,
                      unsigned char *out)
{
    CWMImageInfo ii;
    CWMIStrCodecParam scp;
    CWMImageBufferInfo bi;
    CTXSTRCODEC ctx = NULL;
    struct WMPStream *ws = NULL;
    unsigned char *buf;
    size_t cb = 16 + (size_t)len + 0x10000;
    int rc = -1;

    buf = (unsigned char *)calloc(1, cb);
    if (!buf) return -2;
    make_header(buf, p, w, h);
    memcpy(buf + 16, stream, (size_t)len);
    if (CreateWS_Memory(&ws, buf, cb) != WMP_errSuccess) { free(buf); return -3; }

    memset(&ii, 0, sizeof ii);
    memset(&scp, 0, sizeof scp);
    scp.pWStream = ws;
    if (ImageStrDecGetInfo(&ii, &scp) != ICERR_OK) { rc = -4; goto done; }
    ii.cfColorFormat = CF_RGB;
    ii.bdBitDepth = BD_8;
    ii.cBitsPerUnit = 32;
    ii.bRGB = bRGB;
    ii.cLeadingPadding = 0;
    ii.cROILeftX = 0; ii.cROITopY = 0;
    ii.cROIWidth = ii.cWidth; ii.cROIHeight = ii.cHeight;
    ii.cThumbnailWidth = ii.cWidth; ii.cThumbnailHeight = ii.cHeight;
    ii.oOrientation = O_NONE;
    ii.cPostProcStrength = 0;
    ii.fPaddedUserBuffer = FALSE;
    scp.uAlphaMode = p->alpha ? 2 : 0;
    scp.sbSubband = SB_ALL;
    scp.bVerbose = FALSE;
    if (ImageStrDecInit(&ii, &scp, &ctx) != ICERR_OK) { rc = -5; goto done; }
    memset(&bi, 0, sizeof bi);
    bi.pv = out;
    bi.cLine = (size_t)h;
    bi.cbStride = (size_t)w * 4;
    {
        /* REENTRANT_MODE: one macroblock row per call, with one row of delay (as the engine's
         * loop and jxrlib's glue both do). */
        size_t row, rows = ((size_t)h + 15) / 16 + 1, lines = 0;
        for (row = 0; row < rows; ++row) {
            bi.uiFirstMBRow = row;
            bi.uiLastMBRow = row;
            if (ImageStrDecDecode(ctx, &bi, &lines) != ICERR_OK) { rc = -6; ImageStrDecTerm(ctx); goto done; }
        }
    }
    ImageStrDecTerm(ctx);
    rc = 0;
done:
    ws->Close(&ws);
    free(buf);
    return rc;
}

typedef struct hdp_enc {
    int qp_y, qp_uv, qp_a;     /* quantiser indices for Y, chroma, alpha (all bands) */
    int subband;               /* 0 SB_ALL, 1 SB_NO_FLEXBITS, 2 SB_NO_HIGHPASS, 3 SB_DC_ONLY */
    int cf_internal;           /* internal colour format (3 = YUV_444) */
} hdp_enc;

/* Encode w x h x 4 bytes (order per bRGB) to a plane stream without signature and image header.
 * Writes at most cap bytes; returns the stream length, or a negative error. */
EXPORT int hdp_encode(const unsigned char *in, const hdp_hdr *p, const hdp_enc *e, int w, int h, int bRGB,
                      unsigned char *outbuf, int cap)
{
    CWMImageInfo ii;
    CWMIStrCodecParam scp;
    CWMImageBufferInfo bi;
    CTXSTRCODEC ctx = NULL;
    struct WMPStream *ws = NULL;
    size_t cb = (size_t)w * h * 8 + 0x10000, used;
    unsigned char *buf, *tmp;
    unsigned char expect[16];
    int rc;

    buf = (unsigned char *)calloc(1, cb);
    tmp = (unsigned char *)malloc((size_t)w * h * 4);
    if (!buf || !tmp) { free(buf); free(tmp); return -2; }
    memcpy(tmp, in, (size_t)w * h * 4);
    if (CreateWS_Memory(&ws, buf, cb) != WMP_errSuccess) { free(buf); free(tmp); return -3; }

    memset(&ii, 0, sizeof ii);
    memset(&scp, 0, sizeof scp);
    ii.cWidth = (size_t)w;
    ii.cHeight = (size_t)h;
    ii.cfColorFormat = CF_RGB;
    ii.bdBitDepth = BD_8;
    ii.cBitsPerUnit = 32;
    ii.bRGB = bRGB;
    ii.oOrientation = O_NONE;
    scp.pWStream = ws;
    scp.cfColorFormat = (COLORFORMAT)e->cf_internal;
    scp.bdBitDepth = BD_LONG;
    scp.olOverlap = (OVERLAP)p->overlap;
    scp.bfBitstreamFormat = SPATIAL;
    scp.cChannel = 4;
    scp.uAlphaMode = p->alpha ? 3 : 0;
    scp.sbSubband = (SUBBAND)e->subband;
    scp.uiTrimFlexBits = 0;
    scp.bUseHardTileBoundaries = p->subversion == 9;
    scp.uiDefaultQPIndex = (U8)e->qp_y;
    scp.uiDefaultQPIndexYLP = (U8)e->qp_y;
    scp.uiDefaultQPIndexYHP = (U8)e->qp_y;
    scp.uiDefaultQPIndexU = scp.uiDefaultQPIndexULP = scp.uiDefaultQPIndexUHP = (U8)e->qp_uv;
    scp.uiDefaultQPIndexV = scp.uiDefaultQPIndexVLP = scp.uiDefaultQPIndexVHP = (U8)e->qp_uv;
    scp.uiDefaultQPIndexAlpha = (U8)e->qp_a;

    if (ImageStrEncInit(&ii, &scp, &ctx) != ICERR_OK) { rc = -4; goto done; }
    {
        int y;
        for (y = 0; y < h; y += 16) {   /* one macroblock row per call, as jxrlib's glue does */
            memset(&bi, 0, sizeof bi);
            bi.pv = tmp + (size_t)y * w * 4;
            bi.cLine = (size_t)(h - y < 16 ? h - y : 16);
            bi.cbStride = (size_t)w * 4;
            if (ImageStrEncEncode(ctx, &bi) != ICERR_OK) { rc = -5; ImageStrEncTerm(ctx); goto done; }
        }
    }
    if (ImageStrEncTerm(ctx) != ICERR_OK) { rc = -6; goto done; }
    ws->GetPos(ws, &used);
    make_header(expect, p, w, h);
    if (used < 16 || memcmp(buf, expect, 16) != 0) { rc = -7; goto done; }  /* header not the engine's */
    if ((int)(used - 16) > cap) { rc = -8; goto done; }
    memcpy(outbuf, buf + 16, used - 16);
    rc = (int)(used - 16);
done:
    ws->Close(&ws);
    free(buf);
    free(tmp);
    return rc;
}

/* Raw access to the 16 synthesized header bytes, for tests. */
EXPORT void hdp_header(const hdp_hdr *p, int w, int h, unsigned char *out16) { make_header(out16, p, w, h); }

extern int g_idv;
EXPORT void hdp_set_variant(int v) { g_idv = v; }
extern int g_idgain_q16;
EXPORT void hdp_set_gain_q16(int g) { g_idgain_q16 = g; }
extern int g_iddc_dec_q16, g_iddc_dec_round, g_iddc_enc_q16;
EXPORT void hdp_set_dc(int dec_q16, int dec_round, int enc_q16) { g_iddc_dec_q16 = dec_q16; g_iddc_dec_round = dec_round; g_iddc_enc_q16 = enc_q16; }
