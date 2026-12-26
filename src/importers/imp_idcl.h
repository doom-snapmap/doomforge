/* imp_idcl.h -- Clean-room readers for id Tech 7/8 IDCL .resources containers (DOOM Eternal v12,
 * DOOM: The Dark Ages v13), the Eternal .streamdb stream databases, BIM v21 image stubs, and the
 * Oodle Kraken stream codec loaded at runtime from the user's own game install.
 *
 * Nothing here ships or embeds game bytes or the codec: the codec DLL is resolved from
 * DOOMFORGE_OODLE_LIBRARY / OODLE_LIBRARY or the user's DOOM Eternal folder and loaded with
 * LoadLibraryExW; when it is absent, compressed bodies fail with DF_IMPORT_OODLE_UNAVAILABLE.
 * Formats follow the maintained snaphak-re readers (doomforge/eternal/read/resources.py,
 * doomforge/darkages/read/resources.py, doomforge/eternal/read/streamdb.py,
 * doomforge/eternal/rules/texture.py) measured against Eternal build 25216728.
 */
#ifndef DF_IMP_IDCL_H
#define DF_IMP_IDCL_H

#include "imp_internal.h"

#include <cstdint>
#include <string>
#include <unordered_map>
#include <vector>

/* ---------------- Oodle (runtime-loaded from the user's install) ---------------- */

struct imp_oodle_info_t {
    bool loaded = false;
    std::string path;      /* absolute path of the loaded DLL */
    std::string filename;  /* basename for receipts */
    uint64_t byte_size = 0;
    std::string source;    /* "env:DOOMFORGE_OODLE_LIBRARY", "env:OODLE_LIBRARY", "install" */
};

/* Resolve and load the codec once per process. hint_root may be an install folder, its base/
 * folder, or a .resources file inside it. Returns false (with DF_IMPORT_OODLE_UNAVAILABLE when
 * diags is non-null) when no codec can be found or the DLL lacks OodleLZ_Decompress. */
bool imp_oodle_acquire(const std::string &hint_root, imp_oodle_info_t *out_info, df_diag_list_t *diags);

/* Decode one Kraken stream to exactly out_len bytes. */
bool imp_oodle_decode(const uint8_t *src, size_t src_len, uint8_t *dst, size_t out_len);

/* Testing hook: forget the cached codec so a later acquire re-resolves (environment changes). */
void imp_oodle_reset_for_tests(void);

/* ---------------- IDCL containers ---------------- */

struct imp_idcl_entry_t {
    std::string res_type;
    std::string name;
    std::string loose_disk_path; /* non-empty for a loose file in a staging folder */
    int archive = -1;            /* index into imp_idcl_mount_t::archives */
    uint32_t row = 0;            /* row index in its archive */
    uint64_t data_offset = 0;
    uint64_t comp_size = 0;
    uint64_t uncomp_size = 0;
    uint64_t checksum = 0;
    uint64_t timestamp = 0;
    uint64_t stream_hash = 0;
    uint32_t res_version = 0;
    uint16_t comp_mode = 0;      /* 0 = stored, 2 = Oodle Kraken */
    uint32_t dep_first = 0;
    uint32_t dep_count = 0;
    uint32_t idcl_version = 12;
};

struct imp_idcl_archive_t {
    std::string path;
    std::string rel;             /* path relative to the mount root, forward slashes */
    uint32_t version = 0;
    uint64_t file_size = 0;
    std::vector<std::string> strings;
    std::vector<uint64_t> dep_rows;   /* pairs: type string index, name string index */
    std::vector<uint32_t> dep_index;  /* entry dependency slice -> dep row */
};

struct imp_streamdb_hit_t {
    uint32_t db = 0;
    uint32_t offset16 = 0;
    uint32_t size = 0;
};

struct imp_idcl_mount_t {
    std::string root;            /* install folder or staging folder */
    std::string base_dir;        /* folder holding the .resources (install base/ or root) */
    std::vector<imp_idcl_archive_t> archives;
    std::vector<imp_idcl_entry_t> entries;            /* one authoritative copy per (type, name) */
    std::unordered_map<std::string, size_t> by_key;   /* "type\nname" -> entries index */
    std::vector<std::string> streamdb_paths;
    std::unordered_multimap<uint64_t, imp_streamdb_hit_t> streams;
    bool streams_loaded = false;
};

enum imp_idcl_scope_t {
    IMP_IDCL_SCOPE_ALL = 0,       /* every archive under the root */
    IMP_IDCL_SCOPE_SHARED = 1     /* gameresources* family (Eternal) / common archives only */
};

/* Parse one archive's metadata (never reads bodies). */
bool imp_idcl_parse_archive(const std::string &path, imp_idcl_archive_t *out_archive,
                            std::vector<imp_idcl_entry_t> *out_rows, df_diag_list_t *diags);

/* Mount a single .resources file, an install folder, a base/ folder, or a loose staging folder. */
bool imp_idcl_mount(const char *root, uint32_t expected_version, imp_idcl_scope_t scope,
                    imp_idcl_mount_t *out_mount, df_diag_list_t *diags);

const imp_idcl_entry_t *imp_idcl_find(const imp_idcl_mount_t &m, const std::string &type, const std::string &name);

/* Read and decode one body (stored or Oodle). */
bool imp_idcl_read(const imp_idcl_mount_t &m, const imp_idcl_entry_t &e, std::vector<uint8_t> *out,
                   df_diag_list_t *diags);

/* Typed dependency rows of an entry: pairs of (type, name). */
void imp_idcl_dependencies(const imp_idcl_mount_t &m, const imp_idcl_entry_t &e,
                           std::vector<std::pair<std::string, std::string>> *out);

/* ---------------- BIM v21 images ---------------- */

struct imp_bim_mip_t {
    int level = 0, w = 0, h = 0;
    int decompressed_size = 0, compressed = 0, compressed_size = 0, cum_streamdb = 0;
};

struct imp_bim_info_t {
    int version = 0, texture_type = 0, material_kind = 0;
    int width = 0, height = 0, depth = 0, mip_count = 0;
    int texture_format = 0;
    int is_streamed = 0, streamdb_mip_count = 0, min_mip = 0;
    std::vector<imp_bim_mip_t> mips;
    size_t resident_offset = 0; /* byte offset of the resident tail in the stub */
};

bool imp_bim_parse(const uint8_t *stub, size_t len, imp_bim_info_t *out, std::string *err);

/* Eternal textureFormat -> human label ("BC1", "BC7", ...) or "" when unknown. */
const char *imp_bim_format_label(int texture_format);

/* Calculate the stream FileID for an image stream hash at a streamed mip count (models use -6). */
uint64_t imp_stream_file_id(uint64_t stream_hash, int mip_count);

/* Decode the largest available mip of a BIM image resource to tightly packed RGBA8.
 * Streamed mips come from the install's .streamdb files. */
bool imp_bim_decode_rgba(imp_idcl_mount_t &m, const imp_idcl_entry_t &e,
                         std::vector<uint8_t> *out_rgba, int *out_w, int *out_h,
                         imp_bim_info_t *out_info, df_diag_list_t *diags);

#endif /* DF_IMP_IDCL_H */
