/* probe.c -- call one of the engine's page-decoder helpers on caller data (research aid).
 * usage: probe.exe <exe> <rva hex> <nargs 1..8> <in.bin> <out.bin>
 *   in.bin: a 64 KiB arena of int16; argument i points at arena + offs[i] (shorts), offsets read
 *   from the first 8 int32 of the file, followed by the arena. out.bin: the arena afterwards.
 */
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static const unsigned short CONSTS[14] = { 1, 0, 0xFFFF, 0x200, 0xFF, 1, 0, 6, 3, 0x10, 4, 8, 0x40, 2 };
typedef void (*f8)(void*,void*,void*,void*,void*,void*,void*,void*);
int main(int argc, char **argv)
{
    HMODULE m = LoadLibraryExA(argv[1], NULL, DONT_RESOLVE_DLL_REFERENCES);
    unsigned rva = (unsigned)strtoul(argv[2], NULL, 16);
    int nargs = atoi(argv[3]), i, k;
    FILE *in = fopen(argv[4], "rb"), *out;
    int offs[8];
    short *arena = (short *)_aligned_malloc(0x20000, 64);
    void *a[8];
    unsigned short *c = (unsigned short *)((unsigned char *)m + 0x726d380u);
    for (i = 0; i < 14; ++i) for (k = 0; k < 8; ++k) c[i * 8 + k] = CONSTS[i];
    fread(offs, 4, 8, in);
    fread(arena, 2, 0x10000, in);
    fclose(in);
    for (i = 0; i < 8; ++i) a[i] = arena + offs[i];
    ((f8)((unsigned char *)m + rva))(a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7]);
    out = fopen(argv[5], "wb");
    fwrite(arena, 2, 0x10000, out);
    fclose(out);
    (void)nargs;
    return 0;
}
