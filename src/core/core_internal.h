/* core_internal.h -- Private helpers shared across src/core/*.c translation units. */
#ifndef DF_CORE_INTERNAL_H
#define DF_CORE_INTERNAL_H

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stddef.h>
#include <stdint.h>

#include "df_core.h"

typedef struct df_strbuf_s {
    char *data;
    size_t len;
    size_t cap;
    int oom;
} df_strbuf_t;

void df_sb_init(df_strbuf_t *sb);
void df_sb_free(df_strbuf_t *sb);
int df_sb_append_n(df_strbuf_t *sb, const char *s, size_t n);
int df_sb_append(df_strbuf_t *sb, const char *s);
int df_sb_append_char(df_strbuf_t *sb, char c);
int df_sb_append_json_escaped(df_strbuf_t *sb, const char *s, size_t n);
char *df_sb_detach(df_strbuf_t *sb, size_t *out_len);

char *df_core_strdup(const char *s);
char *df_core_strndup(const char *s, size_t n);

void df_core_sha256_hex(const void *data, size_t len, char out_hex[65]);

int df_core_file_exists(const char *path);
int df_core_dir_exists(const char *path);
int df_core_ensure_dir_recursive(const char *dir_path);
int df_core_ensure_parent_dirs(const char *file_path);

/* Read whole file into malloc'd buffer with an extra NUL terminator at (*out_bytes)[*out_len]. */
int df_core_read_file_bytes(const char *path, unsigned char **out_bytes, size_t *out_len);

/* Stage bytes to a sibling temporary file and atomically replace target_path via MoveFileExA. */
int df_core_atomic_write_bytes(const char *target_path, const void *bytes, size_t len);

/* Normalize a mod-relative path to forward slashes, rejecting absolute paths and '..' segments. */
int df_core_normalize_rel_path(const char *rel_path, char *out_slash, size_t cap);

/* Join mod_dir + normalized rel_path using Windows backslashes. */
int df_core_join_mod_path(const char *mod_dir, const char *rel_path, char *out_full, size_t cap);

#endif /* DF_CORE_INTERNAL_H */
