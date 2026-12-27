/* oracle.c -- run DOOM 2016's own page decoder (Mega2PageDecode) offline.
 *
 * Maps the installed DOOMx64vk.exe or DOOMx64.exe (build 13954591) with
 * LoadLibraryEx(DONT_RESOLVE_DLL_REFERENCES): the image is mapped and relocated but no import is
 * bound and no entry point runs. The decoder is pure CPU code on a stack arena, so it can be
 * called directly. The RVA is checked against the signature the product resolves
 * (snapmap-plus src/backend/signatures.c, "Mega2PageDecode").
 *
 * usage: oracle.exe <exe> <rva hex> <pages.bin> <out.bin>
 *   pages.bin: repeated { u32 size; size bytes of stored page (header lengths big-endian) }
 *   out.bin:   0x50000 bytes per page, the decoder's five planes, or all 0xEE on a fault
 */
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef void (*decode_fn)(const unsigned char *hdr, const unsigned char *payload, void *unused,
                          unsigned char *out);

static const unsigned char SIG[] = {
    0x40,0x55,0x56,0x57,0x41,0x54,0x41,0x55,0x41,0x56,0x41,0x57,0x48,0x81,0xEC,0x30,0x01,0x00,0x00,
    0x48,0x8D,0x6C,0x24,0x40,0x48,0xC7,0x45,0x10,0xFE,0xFF,0xFF,0xFF,0x48,0x89,0x9D,0x40,0x01,0x00,0x00,
    0x48,0x8B,0x05 };

/* The decoder's SSE2 word constants live in .bss and are filled by a static initializer at
 * process start (Vulkan code near RVA 0x2504f3), which does not run here. Values read from the
 * running game (13954591, Vulkan), eight u16 lanes each. Vulkan block at RVA 0x726d380; the
 * OpenGL block (RVA 0x5b7c8b0) was located from the same stage-2 transform's references
 * (Vulkan 0x1b23690 -> OpenGL 0x1b3dbb0) and is verified by identical output on stock pages. */
static const unsigned short CONSTS[14] = { 1, 0, 0xFFFF, 0x200, 0xFF, 1, 0, 6, 3, 0x10, 4, 8, 0x40, 2 };

#define OUT_SIZE 0x50000
#define SLACK    0x40000

typedef struct job { decode_fn fn; unsigned char *page; unsigned char *out; int faulted; DWORD code; } job;

static DWORD WINAPI run(LPVOID p)
{
    job *j = (job *)p;
    __try { j->fn(j->page, j->page + 16, NULL, j->out); }
    __except (j->code = GetExceptionCode(), EXCEPTION_EXECUTE_HANDLER) { j->faulted = 1; }
    return 0;
}

int main(int argc, char **argv)
{
    HMODULE m;
    unsigned rva;
    FILE *in, *out;
    unsigned char *page, *buf;
    unsigned size;
    int n = 0, bad = 0;
    if (argc != 5) { fprintf(stderr, "usage: oracle <exe> <rva> <pages.bin> <out.bin>\n"); return 2; }
    m = LoadLibraryExA(argv[1], NULL, DONT_RESOLVE_DLL_REFERENCES);
    if (!m) { fprintf(stderr, "LoadLibraryEx failed %lu\n", GetLastError()); return 1; }
    rva = (unsigned)strtoul(argv[2], NULL, 16);
    if (memcmp((unsigned char *)m + rva, SIG, sizeof SIG) != 0) { fprintf(stderr, "signature mismatch at 0x%X\n", rva); return 1; }
    {
        unsigned crva = rva == 0x1A4BC80u ? 0x726d380u : rva == 0x1A64C70u ? 0x5b7c8b0u : 0;
        unsigned short *c;
        int i, k2;
        if (!crva) { fprintf(stderr, "no constant table for this RVA\n"); return 1; }
        c = (unsigned short *)((unsigned char *)m + crva);
        for (i = 0; i < 14; ++i) for (k2 = 0; k2 < 8; ++k2) c[i * 8 + k2] = CONSTS[i];
    }
    in = fopen(argv[3], "rb");
    out = fopen(argv[4], "wb");
    if (!in || !out) { fprintf(stderr, "cannot open files\n"); return 1; }
    page = (unsigned char *)malloc(0x40000 + SLACK);
    buf = (unsigned char *)malloc(OUT_SIZE);
    while (fread(&size, 4, 1, in) == 1) {
        job j;
        HANDLE t;
        int k;
        if (size > 0x40000 || fread(page, 1, size, in) != size) { fprintf(stderr, "bad input\n"); return 1; }
        memset(page + size, 0, 0x40000 + SLACK - size);
        for (k = 4; k <= 0xC; k += 2) { unsigned char c = page[k]; page[k] = page[k + 1]; page[k + 1] = c; }
        memset(buf, 0, OUT_SIZE);
        memset(&j, 0, sizeof j);
        j.fn = (decode_fn)((unsigned char *)m + rva);
        j.page = page;
        j.out = buf;
        t = CreateThread(NULL, 8u << 20, run, &j, STACK_SIZE_PARAM_IS_A_RESERVATION, NULL);
        WaitForSingleObject(t, INFINITE);
        CloseHandle(t);
        if (j.faulted) { memset(buf, 0xEE, OUT_SIZE); ++bad; if (bad < 4) fprintf(stderr, "page %d faulted 0x%08lX\n", n, j.code); }
        fwrite(buf, 1, OUT_SIZE, out);
        ++n;
    }
    fclose(out);
    printf("decoded %d pages, %d faulted\n", n, bad);
    return 0;
}
