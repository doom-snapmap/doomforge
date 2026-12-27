/* mcp_server.c -- Resident Doomforge Model Context Protocol (MCP) JSON-RPC 2.0
 * server over binary stdio. Supports both `Content-Length: <N>\r\n\r\n` framing
 * and newline-delimited JSON-RPC 2.0 (matching response framing per request) and
 * keeps a single df_core_ctx_t warm for the lifetime of the server process.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <fcntl.h>
#include <io.h>
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cli_internal.h"

#define MCP_FRAME_NDJSON         1
#define MCP_FRAME_CONTENT_LENGTH 2

typedef struct mcp_rx_s {
    char *buf;
    size_t len;
    size_t cap;
    size_t off;
    int eof;
} mcp_rx_t;

static void mcp_rx_init(mcp_rx_t *rx)
{
    memset(rx, 0, sizeof(*rx));
}

static void mcp_rx_free(mcp_rx_t *rx)
{
    free(rx->buf);
    memset(rx, 0, sizeof(*rx));
}

static void mcp_rx_compact(mcp_rx_t *rx)
{
    if (rx->off == 0) return;
    if (rx->off >= rx->len) {
        rx->off = 0;
        rx->len = 0;
        return;
    }
    memmove(rx->buf, rx->buf + rx->off, rx->len - rx->off);
    rx->len -= rx->off;
    rx->off = 0;
}

static int mcp_rx_append(mcp_rx_t *rx, const char *data, size_t n)
{
    if (rx->off > 4096) mcp_rx_compact(rx);
    if (rx->len + n + 1 > rx->cap) {
        size_t nc = rx->cap ? rx->cap * 2 : 8192;
        char *grown;
        while (nc < rx->len + n + 1) nc *= 2;
        grown = (char *)realloc(rx->buf, nc);
        if (!grown) return 0;
        rx->buf = grown;
        rx->cap = nc;
    }
    memcpy(rx->buf + rx->len, data, n);
    rx->len += n;
    rx->buf[rx->len] = '\0';
    return 1;
}

static int parse_content_length_header(const char *hdr, size_t hdr_len, size_t *out_len)
{
    size_t i = 0;
    const char *needle = "content-length:";
    size_t nlen = 15;
    *out_len = 0;
    while (i + nlen <= hdr_len) {
        if (_strnicmp(hdr + i, needle, nlen) == 0 &&
            (i == 0 || hdr[i - 1] == '\n' || hdr[i - 1] == '\r')) {
            size_t p = i + nlen;
            unsigned long long val = 0;
            int digits = 0;
            while (p < hdr_len && (hdr[p] == ' ' || hdr[p] == '\t')) p++;
            while (p < hdr_len && isdigit((unsigned char)hdr[p])) {
                val = val * 10ULL + (unsigned long long)(hdr[p] - '0');
                p++;
                digits++;
            }
            if (digits > 0 && val <= (128ULL << 20)) {
                *out_len = (size_t)val;
                return 1;
            }
            return 0;
        }
        i++;
    }
    return 0;
}

/* Reads one complete JSON-RPC message, auto-detecting Content-Length vs NDJSON.
 * Returns 1 on message extracted, 0 on clean EOF, -1 on unrecoverable framing error. */
static int mcp_read_message(int fd_in, mcp_rx_t *rx,
                            char **out_json, size_t *out_len, int *out_framing)
{
    *out_json = NULL;
    *out_len = 0;
    *out_framing = MCP_FRAME_NDJSON;

    for (;;) {
        /* Skip leading whitespace / blank lines between frames */
        while (rx->off < rx->len) {
            char c = rx->buf[rx->off];
            if (c == ' ' || c == '\t' || c == '\r' || c == '\n') rx->off++;
            else break;
        }

        if (rx->off < rx->len) {
            const char *cur = rx->buf + rx->off;
            size_t avail = rx->len - rx->off;

            if (cur[0] == '{' || cur[0] == '[') {
                /* Newline-delimited JSON-RPC 2.0 */
                const char *nl = (const char *)memchr(cur, '\n', avail);
                if (nl) {
                    size_t mlen = (size_t)(nl - cur);
                    size_t trim = mlen;
                    while (trim > 0 && (cur[trim - 1] == '\r' || cur[trim - 1] == ' ' || cur[trim - 1] == '\t')) {
                        trim--;
                    }
                    *out_json = df_cli_strndup(cur, trim);
                    *out_len = trim;
                    *out_framing = MCP_FRAME_NDJSON;
                    rx->off += mlen + 1;
                    return *out_json != NULL ? 1 : -1;
                }
                if (rx->eof) {
                    size_t trim = avail;
                    while (trim > 0 && isspace((unsigned char)cur[trim - 1])) trim--;
                    *out_json = df_cli_strndup(cur, trim);
                    *out_len = trim;
                    *out_framing = MCP_FRAME_NDJSON;
                    rx->off = rx->len;
                    return *out_json != NULL ? 1 : -1;
                }
            } else {
                /* LSP / MCP Content-Length header framing */
                size_t h_idx = 0;
                size_t term_len = 0;
                int found_term = 0;
                for (h_idx = 0; h_idx + 1 < avail; h_idx++) {
                    if (h_idx + 3 < avail &&
                        cur[h_idx] == '\r' && cur[h_idx + 1] == '\n' &&
                        cur[h_idx + 2] == '\r' && cur[h_idx + 3] == '\n') {
                        term_len = 4;
                        found_term = 1;
                        break;
                    }
                    if (cur[h_idx] == '\n' && cur[h_idx + 1] == '\n') {
                        term_len = 2;
                        found_term = 1;
                        break;
                    }
                }
                if (found_term) {
                    size_t body_len = 0;
                    size_t body_off = h_idx + term_len;
                    if (!parse_content_length_header(cur, h_idx, &body_len)) {
                        rx->off += body_off;
                        *out_json = df_cli_strdup("INVALID_HEADER");
                        *out_len = strlen(*out_json);
                        *out_framing = MCP_FRAME_CONTENT_LENGTH;
                        return 1;
                    }
                    if (avail - body_off >= body_len) {
                        *out_json = df_cli_strndup(cur + body_off, body_len);
                        *out_len = body_len;
                        *out_framing = MCP_FRAME_CONTENT_LENGTH;
                        rx->off += body_off + body_len;
                        return *out_json != NULL ? 1 : -1;
                    }
                    if (rx->eof) {
                        return 0;
                    }
                } else if (rx->eof) {
                    return 0;
                }
            }
        } else if (rx->eof) {
            return 0;
        }

        {
            char chunk[4096];
            int n = _read(fd_in, chunk, (unsigned int)sizeof(chunk));
            if (n <= 0) {
                rx->eof = 1;
            } else if (!mcp_rx_append(rx, chunk, (size_t)n)) {
                return -1;
            }
        }
    }
}

static int write_all_fd(int fd_out, const char *data, size_t len)
{
    size_t sent = 0;
    while (sent < len) {
        unsigned int chunk = (len - sent) > 65536u ? 65536u : (unsigned int)(len - sent);
        int w = _write(fd_out, data + sent, chunk);
        if (w <= 0) return 0;
        sent += (size_t)w;
    }
    return 1;
}

static int mcp_write_response(int fd_out, int framing, const char *json, size_t json_len)
{
    if (framing == MCP_FRAME_CONTENT_LENGTH) {
        char hdr[64];
        int hlen = snprintf(hdr, sizeof(hdr), "Content-Length: %zu\r\n\r\n", json_len);
        if (hlen <= 0) return 0;
        if (!write_all_fd(fd_out, hdr, (size_t)hlen)) return 0;
        return write_all_fd(fd_out, json, json_len);
    } else {
        if (!write_all_fd(fd_out, json, json_len)) return 0;
        return write_all_fd(fd_out, "\n", 1);
    }
}

/* ---------------- JSON-RPC 2.0 envelope helpers ---------------- */

static void append_rpc_id(df_jbuf_t *out, const df_jval_t *id_val)
{
    if (!id_val) {
        df_jbuf_raw(out, "null");
    } else {
        df_json_serialize(id_val, out, 0, 0);
    }
}

static void build_rpc_error(df_jbuf_t *out, const df_jval_t *id_val, int code, const char *msg)
{
    df_jbuf_raw(out, "{\"jsonrpc\":\"2.0\",\"id\":");
    append_rpc_id(out, id_val);
    df_jbuf_printf(out, ",\"error\":{\"code\":%d,\"message\":", code);
    df_jbuf_str(out, msg ? msg : "Error");
    df_jbuf_raw(out, "}}");
}

static void wrap_mcp_tool_result(df_jbuf_t *rpc_out, const df_jval_t *id_val,
                                 const char *payload_json, int is_error)
{
    const char *safe_json = (payload_json && payload_json[0]) ? payload_json : "{}";
    df_jbuf_raw(rpc_out, "{\"jsonrpc\":\"2.0\",\"id\":");
    append_rpc_id(rpc_out, id_val);
    df_jbuf_raw(rpc_out, ",\"result\":{\"content\":[{\"type\":\"text\",\"text\":");
    df_jbuf_str(rpc_out, safe_json);
    df_jbuf_raw(rpc_out, "}],\"structuredContent\":");
    df_jbuf_raw(rpc_out, safe_json);
    df_jbuf_raw(rpc_out, ",\"isError\":");
    df_jbuf_bool(rpc_out, is_error);
    df_jbuf_raw(rpc_out, "}}");
}

/* ---------------- All 18 MCP Tool Schemas (`tools/list`) ---------------- */

static const char k_mcp_tools_list_json[] =
    "["
    "{"
      "\"name\":\"project_init\","
      "\"description\":\"Initialize a Doomforge .studio/ mod workspace and scaffold Rule-46 starter folders and declarations.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Target mod directory path.\"},"
          "\"id\":{\"type\":\"string\",\"description\":\"Optional 8-character lowercase alphanumeric Snapmap+ salt.\"},"
          "\"name\":{\"type\":\"string\",\"description\":\"Human-readable mod title.\"},"
          "\"author\":{\"type\":\"string\",\"description\":\"Mod author name.\"},"
          "\"template\":{\"type\":\"string\",\"enum\":[\"empty\",\"enemy\",\"weapon\",\"module\",\"hud\",\"skin\",\"prop\"],\"description\":\"Starter template kind.\"}"
        "},"
        "\"required\":[\"mod_dir\"]"
      "}"
    "},"
    "{"
      "\"name\":\"project_inspect\","
      "\"description\":\"Inspect a Doomforge mod directory (mod.json, .studio/ state, file inventory), DOOM 2016 binary asset magic header, .decl/.lua file, or stock archive resource.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"path\":{\"type\":\"string\",\"description\":\"Filesystem path or stock DOOM 2016 resource path to inspect.\"},"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Alias for path when inspecting a mod directory.\"},"
          "\"target\":{\"type\":\"string\",\"description\":\"Alias for path or relative asset path under mod_dir.\"},"
          "\"rel_path\":{\"type\":\"string\",\"description\":\"Optional relative file path inside mod_dir.\"}"
        "}"
      "}"
    "},"
    "{"
      "\"name\":\"project_patch\","
      "\"description\":\"Apply a transactional key-value or text patch to a file inside a mod workspace, recorded in the undo journal.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Target mod directory path.\"},"
          "\"rel_path\":{\"type\":\"string\",\"description\":\"Mod-relative file path (e.g. entities/enemy.decl or mod.json).\"},"
          "\"set\":{\"type\":\"object\",\"description\":\"Key-value map of fields to update or insert (or array of key=value strings).\"},"
          "\"write_text\":{\"type\":\"string\",\"description\":\"Full replacement UTF-8 text payload.\"},"
          "\"actor\":{\"type\":\"string\",\"description\":\"Actor label recorded in undo.journal.\"}"
        "},"
        "\"required\":[\"mod_dir\",\"rel_path\"]"
      "}"
    "},"
    "{"
      "\"name\":\"project_undo\","
      "\"description\":\"Revert the most recent recorded write transaction in the mod's undo journal.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Target mod directory path.\"}"
        "},"
        "\"required\":[\"mod_dir\"]"
      "}"
    "},"
    "{"
      "\"name\":\"asset_cook\","
      "\"description\":\"Compile a raw asset directly with Doomforge's native DOOM 2016 binary compilers (model, image, vt, world, light, wem, bnk, swf, decompile-swf).\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"domain\":{\"type\":\"string\",\"enum\":[\"model\",\"image\",\"vt\",\"world\",\"light\",\"wem\",\"bnk\",\"swf\",\"decompile-swf\"],\"description\":\"Target compiler domain.\"},"
          "\"input_path\":{\"type\":\"string\",\"description\":\"Source asset or directory path.\"},"
          "\"output_path\":{\"type\":\"string\",\"description\":\"Destination cooked binary or output directory path.\"},"
          "\"kind\":{\"type\":\"string\",\"enum\":[\"bmodel\",\"md6\",\"anim\",\"dmodel\",\"pmodel\",\"rebind\"],\"description\":\"Model kind when domain is model.\"},"
          "\"usage\":{\"type\":\"string\",\"enum\":[\"albedo\",\"normal\",\"specular\",\"smoothness\",\"roughness\",\"mask\",\"cubemap\",\"ui\"],\"description\":\"Image usage when domain is image.\"},"
          "\"skeleton_path\":{\"type\":\"string\",\"description\":\"Optional .bmd6skl skeleton path.\"},"
          "\"material_path\":{\"type\":\"string\",\"description\":\"Logical material path.\"},"
          "\"scale\":{\"type\":\"number\",\"description\":\"Geometry scale factor (default 1.0).\"}"
        "},"
        "\"required\":[\"domain\"]"
      "}"
    "},"
    "{"
      "\"name\":\"asset_convert\","
      "\"description\":\"Run any of the 17 snapmap-converters workflows (bmodel, md6, animation, rebind, breakable, particle, collision, sbsp, nav, module, texture, material, vmtr, cubemap, decal, icon, wem), supporting dry_run path planning.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"verb\":{\"type\":\"string\",\"enum\":[\"bmodel\",\"md6\",\"animation\",\"rebind\",\"breakable\",\"particle\",\"collision\",\"sbsp\",\"nav\",\"module\",\"texture\",\"material\",\"vmtr\",\"cubemap\",\"decal\",\"icon\",\"wem\"],\"description\":\"Converter verb.\"},"
          "\"input_path\":{\"type\":\"string\",\"description\":\"Input asset or directory path.\"},"
          "\"output_dir\":{\"type\":\"string\",\"description\":\"Destination mod or staging directory.\"},"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Target Snapmap+ mod folder.\"},"
          "\"name\":{\"type\":\"string\",\"description\":\"Logical relative asset name without extension.\"},"
          "\"scale\":{\"type\":\"number\",\"description\":\"Unit scale factor.\"},"
          "\"z_up\":{\"type\":\"boolean\",\"description\":\"Keep Z-up coordinates.\"},"
          "\"material\":{\"type\":\"string\",\"description\":\"Material override path.\"},"
          "\"portals\":{\"type\":\"string\",\"description\":\"Portal layout (none, four_way, or JSON).\"},"
          "\"validate\":{\"type\":\"boolean\",\"description\":\"Validate existing binary without writing.\"},"
          "\"dry_run\":{\"type\":\"boolean\",\"description\":\"Compute planned output paths and existing conflicts without writing disk.\"},"
          "\"force\":{\"type\":\"boolean\",\"description\":\"Overwrite existing outputs.\"}"
        "},"
        "\"required\":[\"verb\",\"input_path\"]"
      "}"
    "},"
    "{"
      "\"name\":\"mod_build\","
      "\"description\":\"Build and validate a Rule-46 Snapmap+ mod bundle, returning id, tree SHA-256, file count, total bytes, placeable status, and diagnostics.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Target mod directory path.\"},"
          "\"write_manifest\":{\"type\":\"boolean\",\"description\":\"Write .build/manifest.json on disk (default true).\"}"
        "},"
        "\"required\":[\"mod_dir\"]"
      "}"
    "},"
    "{"
      "\"name\":\"mod_audit\","
      "\"description\":\"Execute the 7-layer offline idTech 6 build-check, returning per-layer metrics, 5-meter SnapMap budget projection, and diagnostics with suggested_fix payloads.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Target mod directory path.\"},"
          "\"coop\":{\"type\":\"boolean\",\"description\":\"Include Layer 6 2-peer co-op and cheat-guard audit.\"},"
          "\"all_installed\":{\"type\":\"boolean\",\"description\":\"Check collisions across all installed mods.\"},"
          "\"fix\":{\"type\":\"boolean\",\"description\":\"Apply deterministic safe suggested fixes.\"},"
          "\"max_layer\":{\"type\":\"integer\",\"minimum\":1,\"maximum\":7,\"description\":\"Highest audit layer to execute (1..7).\"}"
        "},"
        "\"required\":[\"mod_dir\"]"
      "}"
    "},"
    "{"
      "\"name\":\"mod_sim\","
      "\"description\":\"Run the embedded C Lua 5.4.9 engine-parity and 2-peer Host/Client co-op chaos simulator on a mod.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Target mod directory path.\"},"
          "\"coop\":{\"type\":\"boolean\",\"description\":\"Simulate 2-peer Host + Client co-op parity.\"},"
          "\"ticks\":{\"type\":\"integer\",\"description\":\"Number of 60 Hz ticks to execute (default 300).\"},"
          "\"loss_pct\":{\"type\":\"integer\",\"description\":\"Simulated unreliable packet loss percentage.\"},"
          "\"reorder_pct\":{\"type\":\"integer\",\"description\":\"Simulated packet reorder percentage.\"},"
          "\"seed\":{\"type\":\"integer\",\"description\":\"Deterministic PRNG seed.\"}"
        "},"
        "\"required\":[\"mod_dir\"]"
      "}"
    "},"
    "{"
      "\"name\":\"live_reload\","
      "\"description\":\"Pre-validate a mod workspace and send a non-blocking hot-reload batch over \\\\\\\\.\\\\pipe\\\\snapmap-plus-livelink* if DOOM 2016 is running, or report clean offline status without launching DOOM.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Optional mod directory path to pre-validate and refresh.\"},"
          "\"pid\":{\"type\":\"integer\",\"description\":\"Optional target DOOM process ID.\"},"
          "\"pipe\":{\"type\":\"string\",\"description\":\"Optional explicit named-pipe path override.\"},"
          "\"preserve_state\":{\"type\":\"boolean\",\"description\":\"Preserve Lua store and entity.state across hot-swap (default true).\"},"
          "\"timeout_ms\":{\"type\":\"integer\",\"description\":\"Pipe connection timeout in milliseconds (default 250).\"}"
        "}"
      "}"
    "},"
    "{"
      "\"name\":\"doomforge_episode_audit\","
      "\"description\":\"Run the Progression Continuity, BFS/DFS Graph Reachability, .rawmap carrier, and deduplicated SHA-256 shared-mod unit-slice closure auditor on a multi-map episode workspace.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"episode_dir\":{\"type\":\"string\",\"description\":\"Target episode workspace directory or episode.json path.\"}"
        "},"
        "\"required\":[\"episode_dir\"]"
      "}"
    "},"
    "{"
      "\"name\":\"doomforge_sandbox\","
      "\"description\":\"Synthesize a deterministic 1-click ephemeral SnapMap test arena .rawmap (ind_totally_blank_room_4x or custom module) in %TEMP%\\\\doomforge-sandbox\\\\ with embedded format-3 Rule-46 mod carrier.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Optional Rule-46 mod workspace directory.\"},"
          "\"preset\":{\"type\":\"string\",\"enum\":[\"auto\",\"enemy\",\"weapon\",\"prop\",\"gui\",\"module\"],\"description\":\"Sandbox test chamber preset.\"},"
          "\"target_def\":{\"type\":\"string\",\"description\":\"Optional explicit placeable or module declaration override.\"},"
          "\"out_rawmap_path\":{\"type\":\"string\",\"description\":\"Optional destination .rawmap path (defaults to %TEMP%\\\\doomforge-sandbox\\\\).\"},"
          "\"seed\":{\"type\":\"integer\",\"description\":\"Deterministic arena seed (default 1).\"}"
        "}"
      "}"
    "},"
    "{"
      "\"name\":\"doomforge_live_reload\","
      "\"description\":\"Pre-gate a mod workspace via Rule-46 build and offline audit (preventing ResourceReconstruct lifetime demotion) and push a < 50 ms EndFrame hot-reload batch over \\\\\\\\.\\\\pipe\\\\snapmap-plus-livelink.<pid>.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Optional Rule-46 mod directory path to pre-validate and reload.\"},"
          "\"pid\":{\"type\":\"integer\",\"description\":\"Optional target DOOM 2016 process ID.\"},"
          "\"pipe\":{\"type\":\"string\",\"description\":\"Optional explicit named-pipe path override.\"},"
          "\"preserve_state\":{\"type\":\"boolean\",\"description\":\"Preserve Lua store and entity.state across hot-swap (default true).\"},"
          "\"domains\":{\"type\":\"array\",\"items\":{\"type\":\"string\"},\"description\":\"Optional list of edited asset domains (materials, textures, md6, fx, audio, hud, scripts).\"},"
          "\"timeout_ms\":{\"type\":\"integer\",\"description\":\"Pipe connection timeout in milliseconds (default 250).\"}"
        "}"
      "}"
    "},"
    "{"
      "\"name\":\"doomforge_vscript_catalog\","
      "\"description\":\"Query Doomforge's 784+ Snapmap+ Lua Engine API + 16 SDK Kits + Structural Event/Branch/Math/Vec3/Co-op/SnapMap/CustomLua visual node catalog with typed pins, realms, and semantic tones.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"query\":{\"type\":\"string\",\"description\":\"Optional fuzzy search query across node IDs, titles, categories, and docs.\"},"
          "\"module\":{\"type\":\"string\",\"description\":\"Optional category or SDK kit filter (e.g. entity, weapon, ai, event, flow, combat, enemy).\"},"
          "\"realm\":{\"type\":\"string\",\"enum\":[\"all\",\"server\",\"client\",\"shared\"],\"description\":\"Optional execution realm filter.\"}"
        "}"
      "}"
    "},"
    "{"
      "\"name\":\"doomforge_vscript_compile\","
      "\"description\":\"Validate and compile a Doomforge visual authoring document (.studio/logic/*.graph.json, .studio/fsm/*.state.json, or .studio/timelines/*.timeline.json) or an entire mod's visual documents into idiomatic Lua 5.4.9 + sourcemaps and comment-preserving 3-way CST-merged .decl files.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"path\":{\"type\":\"string\",\"description\":\"Path to a .graph.json, .state.json, .timeline.json document, or a mod directory to compile all visual docs.\"},"
          "\"doc_path\":{\"type\":\"string\",\"description\":\"Alias for path when compiling a single visual document.\"},"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Mod workspace directory (optional when path is inside <mod_dir>/.studio/).\"},"
          "\"all\":{\"type\":\"boolean\",\"description\":\"Compile all .studio/{logic,fsm,timelines} documents in mod_dir and run 2-peer co-op verification.\"}"
        "}"
      "}"
    "},"
    "{"
      "\"name\":\"doomforge_vscript_inspect\","
      "\"description\":\"Read-only structural inspection of any hand-authored or generated .lua script, extracting requires, enemies, weapons, on.* events, functions, engine/kit API calls, co-op realm summary, visual sidecar status, and -- @df:node line maps without mutating disk.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"lua_path\":{\"type\":\"string\",\"description\":\"Absolute or mod-relative path to the .lua script to inspect.\"},"
          "\"path\":{\"type\":\"string\",\"description\":\"Alias for lua_path.\"},"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Optional mod workspace directory.\"},"
          "\"rel_path\":{\"type\":\"string\",\"description\":\"Optional mod-relative .lua path when mod_dir is supplied.\"}"
        "}"
      "}"
    "},"
    "{"
      "\"name\":\"doomforge_world_builder\","
      "\"description\":\"From-scratch 3D World & Terrain Builder: initialize .studio/worlds/<room>.world.json starter rooms, mutate CSG brushes/doorways/volumes/lights, sculpt/paint 3D heightfield terrain, evaluate fast 3D navmesh & traversal-arc viewport preview JSON, or export Valve-220 .map and cook the full 6-stage SnapMap room module (_world.bmodel, world.bcm, 8 .baas_* navmeshes, .sbsp, .ambientsh, environments/*.decl).\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"action\":{\"type\":\"string\",\"enum\":[\"init\",\"mutate\",\"sculpt\",\"preview\",\"export\"],\"description\":\"World builder action.\"},"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Target mod workspace directory.\"},"
          "\"room_name\":{\"type\":\"string\",\"description\":\"Logical room slug (e.g. arena_01).\"},"
          "\"template_id\":{\"type\":\"string\",\"enum\":[\"arena_starter\",\"outdoor_canyon\",\"two_floor_facility\",\"empty_grid\"],\"description\":\"Starter room template for action=init.\"},"
          "\"op\":{\"description\":\"Mutation operation JSON object or JSON string for action=mutate (add_brush, extrude_face, update_item, delete_item, add_terrain, add_volume).\"},"
          "\"stroke\":{\"type\":\"object\",\"description\":\"Terrain sculpt/paint brush stroke object for action=sculpt ({op, terrain_id, center_xy, end_xy, radius, strength, target_z, paint_layer, seed}).\"},"
          "\"nav_hull\":{\"type\":\"string\",\"enum\":[\"monster48\",\"monster96\",\"monster128\",\"botplayer\"],\"description\":\"AAS2 navigation hull class for action=preview.\"}"
        "},"
        "\"required\":[\"action\",\"mod_dir\"]"
      "}"
    "},"
    "{"
      "\"name\":\"doomforge_compose_entity\","
      "\"description\":\"From-scratch Visual HUD, Enemy & Projectile, Weapon Feel, and Particle/Vector-Field FX Composer: initialize starter sidecars (.hud.json, .enemy.json, .weapon.json, .fx.json), evaluate deterministic 2D/3D preview geometry (responsive 16:9/16:10/21:9 visor rects, 3D projectile arcs & splash spheres, 10m/25m spread & 30-shot recoil curves, 3D particle clouds & .fga velocity arrows), or compile into comment-preserving Rule-46 declarations, BSW v23 GUIs, ASCII .fga vector fields, and co-op safe Lua scripts.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"action\":{\"type\":\"string\",\"enum\":[\"init\",\"compile\",\"preview\"],\"description\":\"Composer action.\"},"
          "\"domain\":{\"type\":\"string\",\"enum\":[\"hud\",\"enemy\",\"weapon\",\"fx\"],\"description\":\"Composer domain.\"},"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Target mod workspace directory (optional for standalone preview).\"},"
          "\"name\":{\"type\":\"string\",\"description\":\"Asset slug name (e.g. slayer_hud, shield_knight, pulse_rifle, rift_vortex).\"},"
          "\"template_id\":{\"type\":\"string\",\"description\":\"Domain starter template (hud: visor_combat|boss_arena_hud|arcade_terminal_3d|coop_squad_hud; enemy: kitbash_shield_knight|kitbash_cyber_imp|custom_rig_boss|flying_artillery; weapon: plasma_burst_rifle|tactical_scatter_shotgun|arc_rail_cannon|melee_crucible; fx: vortex_portal_fga|plasma_muzzle_burst|hellfire_updraft|gore_blood_mist).\"},"
          "\"sidecar_path\":{\"type\":\"string\",\"description\":\"Absolute or mod-relative sidecar JSON path for compile or preview.\"},"
          "\"doc_json\":{\"description\":\"Inline sidecar JSON object or JSON string for action=preview.\"}"
        "},"
        "\"required\":[\"action\"]"
      "}"
    "},"
    "{"
      "\"name\":\"doomforge_code_intel\","
      "\"description\":\"Phase 8 Smart Code Intelligence across all 263 DOOM 2016 decl schemas, 45+ Rule-46/Frontier archetypes, 860 Snapmap+ Lua 5.4 engine APIs + 17 SDK kits, Valve-220 .map FGD entities, .fga vector fields, and live .md6 rig joints/sockets/submeshes/clips: context-aware completions, signature help, hover docs, Ctrl+Click definition & visual-node resolution, rig symbol extraction, Tier-A < 8 ms unsaved buffer linting, and atomic CST quick-fix application.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"action\":{\"type\":\"string\",\"enum\":[\"complete\",\"hover\",\"signature\",\"resolve_def\",\"rig_symbols\",\"lint_fast\",\"apply_fix\",\"bootstrap\"],\"description\":\"Code intelligence query or quick-fix action.\"},"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Mod workspace directory for live asset/symbol indexing.\"},"
          "\"rel_path\":{\"type\":\"string\",\"description\":\"Mod-relative file path (e.g. entities/marauder.decl, scripts/main.lua).\"},"
          "\"buffer_text\":{\"type\":\"string\",\"description\":\"Optional unsaved editor buffer contents (reads rel_path from disk when omitted).\"},"
          "\"line\":{\"type\":\"integer\",\"description\":\"1-based cursor line number.\"},"
          "\"col\":{\"type\":\"integer\",\"description\":\"1-based cursor column number.\"},"
          "\"active_rig\":{\"type\":\"string\",\"description\":\"Optional active .md6.decl, .bmd6skl, or .bmd6model path for joint/tag completion.\"},"
          "\"fix\":{\"description\":\"Quick-fix JSON object or JSON string for action=apply_fix.\"}"
        "},"
        "\"required\":[\"action\"]"
      "}"
    "},"
    "{"
      "\"name\":\"doomforge_frontier_studio\","
      "\"description\":\"Phase 8 Frontier Creation Studios (Studios 1..6: playable, items, kiosk, narrative, atmosphere, director): list authored Frontier sidecars, initialize starter documents, evaluate < 12 ms deterministic 3D/audio/Monte-Carlo preview & simulation JSON, or compile Rule-46 declarations, DeGamma sky/Wwise/BSW/sh_prefab.zip artifacts, and co-op safe Lua 5.4 scripts via 3-way CST merge.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"studio\":{\"type\":\"string\",\"enum\":[\"playable\",\"items\",\"kiosk\",\"narrative\",\"atmosphere\",\"director\"],\"description\":\"Frontier studio domain.\"},"
          "\"action\":{\"type\":\"string\",\"enum\":[\"list\",\"init\",\"preview\",\"compile\",\"mutate\"],\"description\":\"Frontier studio action.\"},"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Target mod workspace directory.\"},"
          "\"subkind\":{\"type\":\"string\",\"description\":\"Optional studio subkind (playable_demon, vehicle, turret, equipment, powerup, perk, loot, kiosk, prefab_kit, music, dialogue, codex, atmosphere, squadmate, wave_director).\"},"
          "\"slug\":{\"type\":\"string\",\"description\":\"Logical asset slug name.\"},"
          "\"template_id\":{\"type\":\"string\",\"description\":\"Optional starter template identifier for action=init.\"},"
          "\"sidecar_path\":{\"type\":\"string\",\"description\":\"Mod-relative Frontier sidecar JSON path for preview or compile.\"},"
          "\"payload\":{\"description\":\"Optional sidecar or mutation JSON object/string for preview or mutate.\"}"
        "},"
        "\"required\":[\"studio\",\"action\",\"mod_dir\"]"
      "}"
    "},"
    "{"
      "\"name\":\"doomforge_deep_tune\","
      "\"description\":\"Phase 8 Deep Engine Fine-Tuning Studios (Studios 7..9): material_mixer (4-layer PBR height-blend mixer, semantic 5-channel type recolourable armor mask painter, hard 2-aux-slot & 32-VK-tex/8-UBO guard, 1-click BC7 .bimage + HDP .vmtr/.mega2 baker), choreographer (91-joint Slayer + 1P syncCameraJoint PiP + Demon + <= 6 companions, polar approach wedges, 0 <= wound_open < player_release <= numFrames-2 guard, CPU-skinned pose-baked .bmodel + ci_editor_prop_0..N carriers.json preview), and skin_matrix (10 stock + mod 1P weapons across FOV 80..130 & handsFovScale 0.50..1.20 with Z_cam < 3.0u clip detector, 91-joint crc=8090 weight normalizer, and 24-pose < 180 ms self-intersection sweep).\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"domain\":{\"type\":\"string\",\"enum\":[\"material_mixer\",\"choreographer\",\"skin_matrix\"],\"description\":\"Deep fine-tuning studio domain.\"},"
          "\"action\":{\"type\":\"string\",\"enum\":[\"inspect\",\"paint_stroke\",\"fill_region\",\"bake_mega2\",\"validate_sync\",\"compile\",\"bake_pose_preview\",\"sweep_weapons_poses\",\"fix_weights\",\"save_sidecar\"],\"description\":\"Deep-tuning action.\"},"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Target mod workspace directory.\"},"
          "\"target_path\":{\"type\":\"string\",\"description\":\"Optional target sidecar or declaration path.\"},"
          "\"params\":{\"type\":\"object\",\"description\":\"Optional domain-specific tuning parameters (layers, brush stroke, sync frames, wedges, companions, fov_deg, hands_fov_scale, vertex_weights).\"}"
        "},"
        "\"required\":[\"domain\",\"action\",\"mod_dir\"]"
      "}"
    "},"
    "{"
      "\"name\":\"doomforge_hud_studio\","
      "\"description\":\"Doomforge HUD Studio across all three HUD authoring routes: Route 1 (Primitives Theme via hud.register_theme gated by a Player HUD logic node), Route 2 (DOOM 2016 Native Default HUD bindings for weapons, playable demons, and equipment via hud.publish_weapon / hud.publish_demon / hud.publish_equipment), and Route 3 (Cross-game UI element catalog & importer for DOOM Eternal, DOOM 3, Dark Ages, and raw SWF feeding Route 1 widgets and Route 2 icon slots).\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"action\":{\"type\":\"string\",\"enum\":[\"list_huds\",\"inspect_hud\",\"save_hud_recipe\",\"evaluate_hud_layout\",\"cook_hud\",\"list_native_bindings\",\"inspect_native_binding\",\"save_native_binding\",\"cook_native_hud\",\"detect_ui_sources\",\"browse_imported_ui\",\"import_ui_element\",\"list_mod_ui_elements\",\"bake_idf_font\",\"cook_gui_terminal\",\"decompile_bswf\"],\"description\":\"HUD Studio RPC action.\"},"
          "\"mod_dir\":{\"type\":\"string\",\"description\":\"Target Rule-46 mod workspace directory.\"},"
          "\"params\":{\"type\":\"object\",\"description\":\"Action-specific HUD recipe, native binding spec, or UI catalog/import query parameters.\"}"
        "},"
        "\"required\":[\"action\"]"
      "}"
    "},"
    "{"
      "\"name\":\"doomforge_import_asset\","
      "\"description\":\"Clean-room local cross-game archive discovery and real asset/UI extraction across DOOM Eternal (IDCL v12 + runtime Oodle + BIM v21 + cswf + idFont), DOOM: The Dark Ages (IDCL v13), DOOM 3 (.pk4), CoD:WaW (.iwd), DOOM 2016 stock, and raw SWF.\","
      "\"inputSchema\":{"
        "\"type\":\"object\","
        "\"properties\":{"
          "\"op\":{\"type\":\"string\",\"enum\":[\"detect\",\"list\",\"ui_catalog\",\"import_ui\",\"import_asset\"],\"description\":\"Importer operation.\"},"
          "\"game\":{\"type\":\"string\",\"enum\":[\"eternal\",\"doom3\",\"darkages\",\"stock2016\",\"codwaw\",\"raw_swf\"],\"description\":\"Source game adapter.\"},"
          "\"source_root\":{\"type\":\"string\",\"description\":\"Optional explicit Steam install directory, .resources/.pk4 archive, or .swf file.\"},"
          "\"ui_category\":{\"type\":\"string\",\"enum\":[\"all\",\"swf\",\"icon\",\"atlas\",\"reticle\",\"font\",\"material\"],\"description\":\"Optional UI category filter for ui_catalog.\"},"
          "\"filter\":{\"type\":\"string\",\"description\":\"Optional case-insensitive substring filter.\"},"
          "\"asset_id\":{\"type\":\"string\",\"description\":\"Asset path or catalog identifier to import.\"},"
          "\"into_mod_dir\":{\"type\":\"string\",\"description\":\"Target Rule-46 mod directory.\"},"
          "\"as_name\":{\"type\":\"string\",\"description\":\"Optional output slug override.\"},"
          "\"emit_crosshair_decl\":{\"type\":\"boolean\",\"description\":\"Emit player/crosshairs/<slug>.decl for imported reticles/icons.\"}"
        "},"
        "\"required\":[\"op\"]"
      "}"
    "},"
    "{"
      "\"name\":\"mount_list\","
      "\"description\":\"List all discovered s&box-style game mounts, local install detection status, codec status, and package/pack counts.\","
      "\"inputSchema\":{\"type\":\"object\",\"properties\":{\"mounts_dir\":{\"type\":\"string\",\"description\":\"Optional override for mounts/ directory.\"}}}"
    "},"
    "{"
      "\"name\":\"mount_packages\","
      "\"description\":\"List declarative packages and multi-member packs across all mounts or one mount id/alias.\","
      "\"inputSchema\":{\"type\":\"object\",\"properties\":{\"mount\":{\"type\":\"string\",\"description\":\"Optional mount id or alias.\"},\"mounts_dir\":{\"type\":\"string\"}}}"
    "},"
    "{"
      "\"name\":\"mount_catalog\","
      "\"description\":\"Browse a mounted game's native archive or UI catalog.\","
      "\"inputSchema\":{\"type\":\"object\",\"properties\":{\"mount\":{\"type\":\"string\"},\"source_root\":{\"type\":\"string\"},\"ui_only\":{\"type\":\"boolean\"},\"ui_category\":{\"type\":\"string\"},\"filter\":{\"type\":\"string\"}},\"required\":[\"mount\"]}"
    "},"
    "{"
      "\"name\":\"mount_import\","
      "\"description\":\"Import an asset from a mounted local game install into a Rule-46 mod workspace.\","
      "\"inputSchema\":{\"type\":\"object\",\"properties\":{\"mount\":{\"type\":\"string\"},\"asset\":{\"type\":\"string\"},\"into_mod_dir\":{\"type\":\"string\"},\"as_name\":{\"type\":\"string\"},\"source_root\":{\"type\":\"string\"}},\"required\":[\"mount\",\"asset\",\"into_mod_dir\"]}"
    "},"
    "{"
      "\"name\":\"mount_build\","
      "\"description\":\"Build a mount package or multi-member pack via python -m mounts emit and run native 7-layer audit + 2-peer co-op sim.\","
      "\"inputSchema\":{\"type\":\"object\",\"properties\":{\"mount\":{\"type\":\"string\"},\"target\":{\"type\":\"string\"},\"out_mod_dir\":{\"type\":\"string\"},\"editor_preview\":{\"type\":\"boolean\"},\"run_audit\":{\"type\":\"boolean\"}},\"required\":[\"mount\",\"target\"]}"
    "}"
    "]";

/* ---------------- MCP Request Dispatcher ---------------- */

static void jval_scalar_to_str(const df_jval_t *v, char *buf, size_t cap)
{
    if (!v || !buf || cap == 0) return;
    if (v->type == DF_JSON_STRING) {
        snprintf(buf, cap, "%s", v->sval ? v->sval : "");
    } else if (v->type == DF_JSON_BOOL) {
        snprintf(buf, cap, "%s", v->bval ? "true" : "false");
    } else if (v->type == DF_JSON_NUMBER) {
        if (v->is_int) snprintf(buf, cap, "%lld", (long long)v->ival);
        else snprintf(buf, cap, "%g", v->nval);
    } else {
        df_jbuf_t tmp;
        df_jbuf_init(&tmp);
        df_json_serialize(v, &tmp, 0, 0);
        snprintf(buf, cap, "%s", tmp.p ? tmp.p : "");
        df_jbuf_free(&tmp);
    }
}

static void handle_tools_call(df_core_ctx_t *core, df_code_intel_ctx_t *ci_ctx,
                              const df_jval_t *id_val,
                              const df_jval_t *params, df_jbuf_t *rpc_out)
{
    const char *tool_name = df_json_str(params, "name", "");
    const df_jval_t *args = df_json_get(params, "arguments");
    df_diag_list_t diags;
    df_jbuf_t payload;
    int ok = 0;

    if (!tool_name[0]) {
        build_rpc_error(rpc_out, id_val, -32602, "tools/call requires params.name");
        return;
    }

    df_diag_list_init(&diags);
    df_jbuf_init(&payload);

    if (strcmp(tool_name, "project_init") == 0) {
        ok = df_cli_do_init(df_json_str(args, "mod_dir", ""),
                            df_json_str(args, "id", NULL),
                            df_json_str(args, "name", "New Doomforge Mod"),
                            df_json_str(args, "author", "Author"),
                            df_json_str(args, "template", "empty"),
                            &payload, &diags);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "project_inspect") == 0) {
        const char *p_path = df_json_str(args, "path", NULL);
        const char *p_mod = df_json_str(args, "mod_dir", NULL);
        const char *p_target = df_json_str(args, "target", NULL);
        const char *p_rel = df_json_str(args, "rel_path", NULL);
        const char *arg_a = NULL;
        const char *arg_b = NULL;

        if (p_path && p_path[0]) {
            arg_a = p_path;
            arg_b = p_rel;
        } else if (p_mod && p_mod[0]) {
            arg_a = p_mod;
            arg_b = (p_rel && p_rel[0]) ? p_rel : p_target;
        } else {
            arg_a = p_target ? p_target : "";
            arg_b = p_rel;
        }
        ok = df_cli_do_inspect(core, NULL, arg_a, arg_b, 1, &payload);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "project_patch") == 0) {
        const char *mod_dir = df_json_str(args, "mod_dir", "");
        const char *rel_path = df_json_str(args, "rel_path", "");
        const char *actor = df_json_str(args, "actor", "mcp");
        const df_jval_t *wt_val = df_json_get(args, "write_text");
        const df_jval_t *set_val = df_json_get(args, "set");
        int has_wt = (wt_val && wt_val->type == DF_JSON_STRING);
        df_patch_kv_t kvs[64];
        char *owned_k[64];
        char *owned_v[64];
        size_t kv_count = 0;
        size_t i;

        memset(kvs, 0, sizeof(kvs));
        memset(owned_k, 0, sizeof(owned_k));
        memset(owned_v, 0, sizeof(owned_v));

        if (set_val && set_val->type == DF_JSON_OBJECT) {
            for (i = 0; i < set_val->count && kv_count < 64; i++) {
                char vbuf[1024];
                jval_scalar_to_str(set_val->pairs[i].val, vbuf, sizeof(vbuf));
                owned_k[kv_count] = df_cli_strdup(set_val->pairs[i].key);
                owned_v[kv_count] = df_cli_strdup(vbuf);
                kvs[kv_count].key = owned_k[kv_count];
                kvs[kv_count].value = owned_v[kv_count];
                kv_count++;
            }
        } else if (set_val && set_val->type == DF_JSON_ARRAY) {
            for (i = 0; i < set_val->count && kv_count < 64; i++) {
                const df_jval_t *it = set_val->items[i];
                if (it && it->type == DF_JSON_STRING && it->sval) {
                    const char *eq = strchr(it->sval, '=');
                    if (eq && eq > it->sval) {
                        owned_k[kv_count] = df_cli_strndup(it->sval, (size_t)(eq - it->sval));
                        owned_v[kv_count] = df_cli_strdup(eq + 1);
                        kvs[kv_count].key = owned_k[kv_count];
                        kvs[kv_count].value = owned_v[kv_count];
                        kv_count++;
                    }
                }
            }
        }

        ok = df_cli_do_patch(mod_dir, rel_path, kvs, kv_count,
                             has_wt ? wt_val->sval : NULL, has_wt,
                             actor, &payload, &diags);
        for (i = 0; i < kv_count; i++) {
            free(owned_k[i]);
            free(owned_v[i]);
        }
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "project_undo") == 0) {
        ok = df_cli_do_undo(df_json_str(args, "mod_dir", ""), &payload, &diags);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "asset_cook") == 0) {
        ok = df_cli_cook_from_json(args, &payload, &diags);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "asset_convert") == 0) {
        ok = df_cli_convert_from_json(args, &payload);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "mod_build") == 0) {
        df_build_summary_t sum;
        int wm = df_json_bool(args, "write_manifest", 1);
        ok = df_cli_do_build(core, df_json_str(args, "mod_dir", ""), wm, &sum, &payload, &diags);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "mod_audit") == 0) {
        df_audit_opts_t opts;
        df_audit_report_t rep;
        opts.check_coop = df_json_bool(args, "coop", 0);
        opts.check_all_installed = df_json_bool(args, "all_installed", 0);
        opts.apply_safe_fixes = df_json_bool(args, "fix", 0);
        opts.max_layer = (int)df_json_i64(args, "max_layer", 7);
        if (opts.max_layer < 1 || opts.max_layer > 7) opts.max_layer = 7;
        ok = df_cli_do_audit(core, df_json_str(args, "mod_dir", ""), &opts, &rep, &payload, &diags);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "mod_sim") == 0) {
        df_sim_opts_t opts;
        df_sim_report_t rep;
        opts.ticks = (int)df_json_i64(args, "ticks", 300);
        opts.coop_peers = df_json_bool(args, "coop", 0) ? 2 : 1;
        opts.packet_loss_pct = (int)df_json_i64(args, "loss_pct", 0);
        opts.reorder_pct = (int)df_json_i64(args, "reorder_pct", 0);
        opts.seed = (uint32_t)df_json_i64(args, "seed", 1);
        ok = df_cli_do_sim(core, df_json_str(args, "mod_dir", ""), &opts, &rep, &payload, &diags);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "live_reload") == 0 ||
             strcmp(tool_name, "doomforge_live_reload") == 0) {
        df_livelink_req_t lreq;
        df_livelink_report_t lrep;
        const char *doms[16];
        size_t dom_count = 0;
        const df_jval_t *darr = df_json_get(args, "domains");

        memset(&lreq, 0, sizeof(lreq));
        lreq.mod_dir = df_json_str(args, "mod_dir", "");
        lreq.pipe_override = df_json_str(args, "pipe", NULL);
        lreq.target_pid = (uint32_t)df_json_i64(args, "pid", 0);
        lreq.timeout_ms = (uint32_t)df_json_i64(args, "timeout_ms", 250);
        lreq.preserve_state = df_json_bool(args, "preserve_state", 1);
        lreq.skip_pregate = df_json_bool(args, "skip_pregate", 0);

        if (darr && darr->type == DF_JSON_ARRAY) {
            size_t di;
            for (di = 0; di < darr->count && dom_count < 16; di++) {
                const df_jval_t *it = darr->items[di];
                if (it && it->type == DF_JSON_STRING && it->sval && it->sval[0]) {
                    doms[dom_count++] = it->sval;
                }
            }
        }
        if (dom_count > 0) {
            lreq.domains = doms;
            lreq.domain_count = dom_count;
        }

        ok = df_cli_do_reload_live_ex(core, &lreq, &lrep, &payload, &diags);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "doomforge_episode_audit") == 0) {
        df_episode_audit_report_t erep;
        ok = df_cli_do_episode_audit(core, df_json_str(args, "episode_dir", ""),
                                     &erep, &payload, &diags);
        df_episode_audit_report_free(&erep);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "doomforge_sandbox") == 0) {
        df_sandbox_req_t sreq;
        df_sandbox_report_t srep;
        memset(&sreq, 0, sizeof(sreq));
        sreq.mod_dir = df_json_str(args, "mod_dir", NULL);
        sreq.preset = df_json_str(args, "preset", "auto");
        sreq.target_def = df_json_str(args, "target_def", NULL);
        sreq.out_rawmap_path = df_json_str(args, "out_rawmap_path", NULL);
        sreq.seed = (uint32_t)df_json_i64(args, "seed", 1);
        ok = df_cli_do_sandbox(core, &sreq, &srep, &payload, &diags);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "doomforge_vscript_catalog") == 0) {
        char *cat_json = df_vscript_catalog_query_json(
            core,
            df_json_str(args, "query", NULL),
            df_json_str(args, "module", NULL),
            df_json_str(args, "realm", NULL),
            &diags);
        ok = (cat_json != NULL);
        wrap_mcp_tool_result(rpc_out, id_val, cat_json ? cat_json : "{\"ok\":false}", !ok);
        free(cat_json);
    }
    else if (strcmp(tool_name, "doomforge_vscript_compile") == 0) {
        const char *p_doc = df_json_str(args, "doc_path", NULL);
        const char *p_path = df_json_str(args, "path", NULL);
        const char *p_mod = df_json_str(args, "mod_dir", NULL);
        int all_flag = df_json_bool(args, "all", 0);
        const char *eff_target = (p_doc && p_doc[0]) ? p_doc : p_path;
        ok = df_cli_do_vscript_compile(core, p_mod, eff_target, all_flag, &payload, &diags);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "doomforge_vscript_inspect") == 0) {
        const char *p_lua = df_json_str(args, "lua_path", NULL);
        const char *p_path = df_json_str(args, "path", NULL);
        const char *p_rel = df_json_str(args, "rel_path", NULL);
        const char *p_mod = df_json_str(args, "mod_dir", NULL);
        const char *eff_lua = (p_lua && p_lua[0]) ? p_lua : ((p_rel && p_rel[0]) ? p_rel : (p_path ? p_path : ""));
        char *ins_json = df_vscript_inspect_lua_json(core, p_mod, eff_lua, &diags);
        df_jval_t *parsed = ins_json ? df_json_parse(ins_json, strlen(ins_json), NULL, 0) : NULL;
        ok = (parsed && df_json_bool(parsed, "ok", 0)) ? 1 : 0;
        df_json_free(parsed);
        wrap_mcp_tool_result(rpc_out, id_val, ins_json ? ins_json : "{\"ok\":false}", !ok);
        free(ins_json);
    }
    else if (strcmp(tool_name, "doomforge_world_builder") == 0) {
        const char *act = df_json_str(args, "action", "preview");
        const char *mdir = df_json_str(args, "mod_dir", "");
        const char *room = df_json_str(args, "room_name", df_json_str(args, "room", "arena_01"));
        const char *tpl = df_json_str(args, "template_id", df_json_str(args, "template", "arena_starter"));
        const char *hull = df_json_str(args, "nav_hull", "monster48");
        const df_jval_t *op_v = df_json_get(args, "op");
        const df_jval_t *st_v = df_json_get(args, "stroke");
        df_jbuf_t op_jb;
        const char *op_str = NULL;
        df_worldedit_brush_req_t stroke;

        df_jbuf_init(&op_jb);
        if (op_v) {
            if (op_v->type == DF_JSON_STRING) {
                op_str = op_v->sval;
            } else {
                df_json_serialize(op_v, &op_jb, 0, 0);
                op_str = op_jb.p;
            }
        } else {
            op_str = df_json_str(args, "op_json", "{}");
        }

        memset(&stroke, 0, sizeof(stroke));
        {
            const df_jval_t *s_obj = (st_v && st_v->type == DF_JSON_OBJECT) ? st_v : args;
            const df_jval_t *cxy = df_json_get(s_obj, "center_xy");
            const df_jval_t *exy = df_json_get(s_obj, "end_xy");
            stroke.op = df_json_str(s_obj, "op", df_json_str(s_obj, "stroke_op", "raise"));
            if (_stricmp(stroke.op, "sculpt") == 0) stroke.op = "raise";
            stroke.terrain_id = df_json_str(s_obj, "terrain_id", NULL);
            if (cxy && cxy->type == DF_JSON_ARRAY && cxy->count >= 2) {
                stroke.center_xy[0] = (float)(cxy->items[0] ? cxy->items[0]->nval : 0.0);
                stroke.center_xy[1] = (float)(cxy->items[1] ? cxy->items[1]->nval : 0.0);
            }
            if (exy && exy->type == DF_JSON_ARRAY && exy->count >= 2) {
                stroke.end_xy[0] = (float)(exy->items[0] ? exy->items[0]->nval : 0.0);
                stroke.end_xy[1] = (float)(exy->items[1] ? exy->items[1]->nval : 0.0);
            }
            stroke.radius = (float)df_json_f64(s_obj, "radius", 256.0);
            stroke.strength = (float)df_json_f64(s_obj, "strength", 32.0);
            stroke.target_z = (float)df_json_f64(s_obj, "target_z", 0.0);
            stroke.paint_layer = (int)df_json_i64(s_obj, "paint_layer", 0);
            stroke.seed = (uint32_t)df_json_i64(s_obj, "seed", 1);
        }

        ok = df_cli_do_worldedit(core, act, mdir, room, tpl, op_str, &stroke, hull, &payload, &diags);
        df_jbuf_free(&op_jb);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "doomforge_compose_entity") == 0) {
        const char *act = df_json_str(args, "action", "preview");
        const char *dom = df_json_str(args, "domain", "");
        const char *mdir = df_json_str(args, "mod_dir", "");
        const char *cname = df_json_str(args, "name", "");
        const char *tpl = df_json_str(args, "template_id", df_json_str(args, "template", ""));
        const char *sc_path = df_json_str(args, "sidecar_path",
                              df_json_str(args, "path", df_json_str(args, "file", "")));
        const df_jval_t *doc_v = df_json_get(args, "doc_json");
        df_jbuf_t doc_jb;
        const char *doc_str = NULL;

        df_jbuf_init(&doc_jb);
        if (doc_v) {
            if (doc_v->type == DF_JSON_STRING) {
                doc_str = doc_v->sval;
            } else {
                df_json_serialize(doc_v, &doc_jb, 0, 0);
                doc_str = doc_jb.p;
            }
        }

        ok = df_cli_do_compose(core, act, dom, mdir, cname, tpl, sc_path, doc_str, &payload, &diags);
        df_jbuf_free(&doc_jb);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "doomforge_code_intel") == 0) {
        const char *act = df_json_str(args, "action", "complete");
        const char *mdir = df_json_str(args, "mod_dir", "");
        const char *rpath = df_json_str(args, "rel_path", df_json_str(args, "file", ""));
        const char *btxt = df_json_str(args, "buffer_text", NULL);
        int line_no = (int)df_json_i64(args, "line", 1);
        int col_no = (int)df_json_i64(args, "col", 1);
        const char *rig = df_json_str(args, "active_rig", NULL);
        const df_jval_t *fix_v = df_json_get(args, "fix");
        df_jbuf_t fix_jb;
        const char *fix_str = NULL;

        df_jbuf_init(&fix_jb);
        if (fix_v) {
            if (fix_v->type == DF_JSON_STRING) fix_str = fix_v->sval;
            else {
                df_json_serialize(fix_v, &fix_jb, 0, 0);
                fix_str = fix_jb.p;
            }
        }
        ok = df_cli_do_code_intel(core, ci_ctx, act, mdir, rpath, btxt,
                                  line_no, col_no, rig, fix_str,
                                  df_json_bool(args, "apply_fixes", 0),
                                  &payload, &diags);
        df_jbuf_free(&fix_jb);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "doomforge_frontier_studio") == 0) {
        const char *studio = df_json_str(args, "studio", "playable");
        const char *act = df_json_str(args, "action", "list");
        const char *mdir = df_json_str(args, "mod_dir", "");
        const char *subkind = df_json_str(args, "subkind", "");
        const char *slug = df_json_str(args, "slug", df_json_str(args, "name", ""));
        const char *tpl = df_json_str(args, "template_id", df_json_str(args, "template", ""));
        const char *sc_path = df_json_str(args, "sidecar_path", df_json_str(args, "sidecar", ""));
        const df_jval_t *pay_v = df_json_get(args, "payload");
        df_jbuf_t pay_jb;
        const char *pay_str = NULL;

        df_jbuf_init(&pay_jb);
        if (pay_v) {
            if (pay_v->type == DF_JSON_STRING) pay_str = pay_v->sval;
            else {
                df_json_serialize(pay_v, &pay_jb, 0, 0);
                pay_str = pay_jb.p;
            }
        }
        ok = df_cli_do_frontier(core, act, studio, mdir, subkind, slug, tpl, sc_path, pay_str, &payload, &diags);
        df_jbuf_free(&pay_jb);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "doomforge_deep_tune") == 0) {
        const char *dom = df_json_str(args, "domain", "material_mixer");
        const char *act = df_json_str(args, "action", "inspect");
        const char *mdir = df_json_str(args, "mod_dir", "");
        const char *tpath = df_json_str(args, "target_path", "");
        const df_jval_t *p_obj = df_json_get(args, "params");
        df_jbuf_t p_jb;

        df_jbuf_init(&p_jb);
        if (p_obj && p_obj->type == DF_JSON_OBJECT) {
            size_t pi;
            int has_tp = (df_json_get(p_obj, "target_path") != NULL);
            df_jbuf_raw(&p_jb, "{");
            for (pi = 0; pi < p_obj->count; pi++) {
                if (pi > 0) df_jbuf_raw(&p_jb, ",");
                df_jbuf_str(&p_jb, p_obj->pairs[pi].key);
                df_jbuf_raw(&p_jb, ":");
                df_json_serialize(p_obj->pairs[pi].val, &p_jb, 0, 0);
            }
            if (!has_tp && tpath[0]) {
                if (p_obj->count > 0) df_jbuf_raw(&p_jb, ",");
                df_jbuf_raw(&p_jb, "\"target_path\":");
                df_jbuf_str(&p_jb, tpath);
            }
            df_jbuf_raw(&p_jb, "}");
        } else if (tpath[0]) {
            df_jbuf_raw(&p_jb, "{\"target_path\":");
            df_jbuf_str(&p_jb, tpath);
            df_jbuf_raw(&p_jb, "}");
        } else if (args) {
            df_json_serialize(args, &p_jb, 0, 0);
        } else {
            df_jbuf_raw(&p_jb, "{}");
        }

        ok = df_cli_do_tune(core, dom, act, mdir, p_jb.p, &payload, &diags);
        df_jbuf_free(&p_jb);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "doomforge_hud_studio") == 0) {
        const char *act = df_json_str(args, "action", "list_huds");
        const char *mdir = df_json_str(args, "mod_dir", "");
        const df_jval_t *p_obj = df_json_get(args, "params");
        df_jbuf_t p_jb;
        df_jbuf_init(&p_jb);
        if (p_obj && p_obj->type == DF_JSON_OBJECT) {
            df_json_serialize(p_obj, &p_jb, 0, 0);
        } else if (args) {
            df_json_serialize(args, &p_jb, 0, 0);
        } else {
            df_jbuf_raw(&p_jb, "{}");
        }
        ok = df_cli_do_hud_studio(core, act, mdir, p_jb.p, &payload, &diags);
        df_jbuf_free(&p_jb);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "doomforge_import_asset") == 0) {
        const char *op = df_json_str(args, "op", df_json_str(args, "action", "detect"));
        const char *game = df_json_str(args, "game", df_json_str(args, "game_kind", "eternal"));
        const char *src_root = df_json_str(args, "source_root", df_json_str(args, "source_path", NULL));
        const char *ui_cat = df_json_str(args, "ui_category", df_json_str(args, "category", NULL));
        const char *flt = df_json_str(args, "filter", df_json_str(args, "query", NULL));
        const char *aid = df_json_str(args, "asset_id", df_json_str(args, "resource_path", ""));
        const char *into_dir = df_json_str(args, "into_mod_dir", df_json_str(args, "mod_dir", ""));
        const char *as_name = df_json_str(args, "as_name", df_json_str(args, "out_slug", NULL));

        if (_stricmp(op, "detect") == 0) {
            df_detected_games_t det;
            df_import_detect_installs(&det);
            df_jbuf_raw(&payload, "{\"ok\":true,\"op\":\"detect\",\"installs\":{");
            df_jbuf_raw(&payload, "\"stock2016\":"); df_jbuf_str(&payload, det.doom2016_root);
            df_jbuf_raw(&payload, ",\"eternal\":"); df_jbuf_str(&payload, det.eternal_root);
            df_jbuf_raw(&payload, ",\"darkages\":"); df_jbuf_str(&payload, det.darkages_root);
            df_jbuf_raw(&payload, ",\"doom3\":"); df_jbuf_str(&payload, det.doom3_root);
            df_jbuf_raw(&payload, ",\"codwaw\":"); df_jbuf_str(&payload, det.codwaw_root);
            df_jbuf_raw(&payload, "}}");
            ok = 1;
        } else if (_stricmp(op, "list") == 0 || _stricmp(op, "ui_catalog") == 0) {
            char *cat_json = NULL;
            if (_stricmp(op, "ui_catalog") == 0) {
                ok = df_import_list_ui_catalog(core, game, src_root, ui_cat, flt, &cat_json, &diags);
            } else {
                ok = df_import_list_assets(core, game, src_root, flt, &cat_json, &diags);
            }
            if (ok && cat_json) {
                df_jbuf_raw(&payload, cat_json);
            } else {
                df_jbuf_raw(&payload, "{\"ok\":false");
                df_jbuf_append_diag_fields(&payload, &diags);
                df_jbuf_raw(&payload, "}");
            }
            if (cat_json) free(cat_json);
        } else if (_stricmp(op, "import_ui") == 0) {
            df_import_ui_req_t ureq;
            df_import_ui_report_t urep;
            memset(&ureq, 0, sizeof(ureq));
            ureq.game_kind = game;
            ureq.source_root = src_root;
            ureq.asset_id = aid;
            ureq.into_mod_dir = into_dir;
            ureq.as_name = as_name;
            ureq.emit_crosshair_decl = df_json_bool(args, "emit_crosshair_decl", 0);
            ok = df_import_ui_element(core, &ureq, &urep, &diags);
            df_jbuf_raw(&payload, "{\"ok\":"); df_jbuf_bool(&payload, ok);
            df_jbuf_raw(&payload, ",\"op\":\"import_ui\",\"ui_category\":"); df_jbuf_str(&payload, urep.ui_category);
            df_jbuf_printf(&payload, ",\"files_written\":%d,\"width\":%d,\"height\":%d,\"glyph_count\":%d,\"dict_count\":%d",
                           urep.files_written, urep.width, urep.height, urep.glyph_count, urep.dict_count);
            df_jbuf_raw(&payload, ",\"material_path\":"); df_jbuf_str(&payload, urep.material_path);
            df_jbuf_raw(&payload, ",\"image_rel\":"); df_jbuf_str(&payload, urep.image_rel);
            df_jbuf_raw(&payload, ",\"font_id\":"); df_jbuf_str(&payload, urep.font_id);
            df_jbuf_raw(&payload, ",\"crosshair_rel\":"); df_jbuf_str(&payload, urep.crosshair_rel);
            df_jbuf_raw(&payload, ",\"ui_recipe_rel\":"); df_jbuf_str(&payload, urep.ui_recipe_rel);
            df_jbuf_append_diag_fields(&payload, &diags);
            df_jbuf_raw(&payload, "}");
        } else {
            df_import_req_t ireq;
            df_import_report_t irep;
            memset(&ireq, 0, sizeof(ireq));
            ireq.game_kind = game;
            ireq.source_root = src_root;
            ireq.asset_spec = aid;
            ireq.into_mod_dir = into_dir;
            ireq.as_name = as_name;
            ok = df_import_asset(core, &ireq, &irep, &diags);
            df_jbuf_raw(&payload, "{\"ok\":"); df_jbuf_bool(&payload, ok);
            df_jbuf_raw(&payload, ",\"op\":\"import_asset\",\"primary_decl\":"); df_jbuf_str(&payload, irep.primary_decl_rel);
            df_jbuf_raw(&payload, ",\"recipe\":"); df_jbuf_str(&payload, irep.recipe_rel);
            df_jbuf_printf(&payload, ",\"files_written\":%d", irep.files_written);
            df_jbuf_append_diag_fields(&payload, &diags);
            df_jbuf_raw(&payload, "}");
        }
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "mount_list") == 0) {
        char *out_j = NULL;
        ok = df_mount_list(core, df_json_str(args, "mounts_dir", NULL), &out_j, &diags);
        df_jbuf_raw(&payload, out_j ? out_j : "{\"ok\":false}");
        if (out_j) free(out_j);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "mount_packages") == 0) {
        char *out_j = NULL;
        ok = df_mount_list_packages(df_json_str(args, "mounts_dir", NULL),
                                    df_json_str(args, "mount", NULL), &out_j, &diags);
        df_jbuf_raw(&payload, out_j ? out_j : "{\"ok\":false}");
        if (out_j) free(out_j);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "mount_catalog") == 0) {
        char *out_j = NULL;
        ok = df_mount_catalog(core, df_json_str(args, "mounts_dir", NULL),
                              df_json_str(args, "mount", ""),
                              df_json_str(args, "source_root", NULL),
                              df_json_bool(args, "ui_only", 0),
                              df_json_str(args, "ui_category", NULL),
                              df_json_str(args, "filter", NULL),
                              &out_j, &diags);
        if (ok && out_j) {
            df_jbuf_raw(&payload, out_j);
        } else {
            df_jbuf_raw(&payload, "{\"ok\":false");
            df_jbuf_append_diag_fields(&payload, &diags);
            df_jbuf_raw(&payload, "}");
        }
        if (out_j) free(out_j);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "mount_import") == 0) {
        df_import_report_t irep;
        memset(&irep, 0, sizeof(irep));
        ok = df_mount_import(core, df_json_str(args, "mounts_dir", NULL),
                             df_json_str(args, "mount", ""),
                             df_json_str(args, "source_root", NULL),
                             df_json_str(args, "asset", ""),
                             df_json_str(args, "into_mod_dir", ""),
                             df_json_str(args, "as_name", NULL),
                             &irep, &diags);
        df_jbuf_raw(&payload, "{\"ok\":"); df_jbuf_bool(&payload, ok);
        df_jbuf_raw(&payload, ",\"op\":\"mount_import\",\"primary_decl\":"); df_jbuf_str(&payload, irep.primary_decl_rel);
        df_jbuf_raw(&payload, ",\"recipe\":"); df_jbuf_str(&payload, irep.recipe_rel);
        df_jbuf_printf(&payload, ",\"files_written\":%d", irep.files_written);
        df_jbuf_append_diag_fields(&payload, &diags);
        df_jbuf_raw(&payload, "}");
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else if (strcmp(tool_name, "mount_build") == 0) {
        char *out_j = NULL;
        ok = df_mount_build_package(core, df_json_str(args, "mounts_dir", NULL),
                                    df_json_str(args, "mount", ""),
                                    df_json_str(args, "target", ""),
                                    df_json_str(args, "out_mod_dir", NULL),
                                    df_json_bool(args, "editor_preview", 0),
                                    df_json_bool(args, "run_audit", 1),
                                    &out_j, &diags);
        df_jbuf_raw(&payload, out_j ? out_j : "{\"ok\":false}");
        if (out_j) free(out_j);
        wrap_mcp_tool_result(rpc_out, id_val, payload.p, !ok);
    }
    else {
        build_rpc_error(rpc_out, id_val, -32602, "Unknown MCP tool name");
    }

    df_jbuf_free(&payload);
    df_diag_list_free(&diags);
}

static void handle_resources_list(const df_core_ctx_t *core, const df_jval_t *id_val, df_jbuf_t *rpc_out)
{
    (void)core;
    df_jbuf_raw(rpc_out, "{\"jsonrpc\":\"2.0\",\"id\":");
    append_rpc_id(rpc_out, id_val);
    df_jbuf_raw(rpc_out, ",\"result\":{\"resources\":["
        "{\"uri\":\"doomforge://info/server\",\"name\":\"Doomforge Server Status\",\"mimeType\":\"application/json\",\"description\":\"Warm archive index, version, and install paths.\"},"
        "{\"uri\":\"doomforge://catalog/converters\",\"name\":\"Snapmap Converters Catalog\",\"mimeType\":\"application/json\",\"description\":\"All 17 snapmap-converters verbs, inputs, and outputs.\"},"
        "{\"uri\":\"doomforge://catalog/templates\",\"name\":\"Project Starter Templates\",\"mimeType\":\"application/json\",\"description\":\"All 7 Rule-46 mod starter templates.\"}"
    "]}}");
}

static void handle_resources_read(const df_core_ctx_t *core, const df_jval_t *id_val,
                                  const df_jval_t *params, df_jbuf_t *rpc_out)
{
    const char *uri = df_json_str(params, "uri", "");
    df_jbuf_t text_jb;

    if (!uri[0]) {
        build_rpc_error(rpc_out, id_val, -32602, "resources/read requires params.uri");
        return;
    }

    df_jbuf_init(&text_jb);

    if (strcmp(uri, "doomforge://info/server") == 0) {
        df_jbuf_raw(&text_jb, "{\"name\":\"doomforge\",\"version\":");
        df_jbuf_str(&text_jb, DOOMFORGE_VERSION);
        df_jbuf_raw(&text_jb, ",\"has_doom_install\":");
        df_jbuf_bool(&text_jb, core ? core->has_doom_install : 0);
        df_jbuf_raw(&text_jb, ",\"doom_root\":");
        df_jbuf_str(&text_jb, core ? core->doom_root : "");
        df_jbuf_raw(&text_jb, ",\"mods_root\":");
        df_jbuf_str(&text_jb, core ? core->mods_root : "");
        df_jbuf_raw(&text_jb, ",\"converter_count\":17,\"tool_count\":28}");
    } else if (strcmp(uri, "doomforge://catalog/converters") == 0) {
        df_cli_convert_catalog_json(&text_jb);
    } else if (strcmp(uri, "doomforge://catalog/templates") == 0) {
        df_cli_templates_catalog_json(&text_jb);
    } else if (strncmp(uri, "doomforge://stock/", 18) == 0) {
        const char *res_path = uri + 18;
        unsigned char *bytes = NULL;
        size_t len = 0;
        if (core && df_core_stock_read(core, res_path, &bytes, &len)) {
            df_jbuf_raw(&text_jb, "{\"resource\":");
            df_jbuf_str(&text_jb, res_path);
            df_jbuf_printf(&text_jb, ",\"bytes\":%zu}", len);
            free(bytes);
        } else {
            df_jbuf_free(&text_jb);
            build_rpc_error(rpc_out, id_val, -32002, "Stock resource not found");
            return;
        }
    } else {
        df_jbuf_free(&text_jb);
        build_rpc_error(rpc_out, id_val, -32002, "Unknown resource URI");
        return;
    }

    df_jbuf_raw(rpc_out, "{\"jsonrpc\":\"2.0\",\"id\":");
    append_rpc_id(rpc_out, id_val);
    df_jbuf_raw(rpc_out, ",\"result\":{\"contents\":[{\"uri\":");
    df_jbuf_str(rpc_out, uri);
    df_jbuf_raw(rpc_out, ",\"mimeType\":\"application/json\",\"text\":");
    df_jbuf_str(rpc_out, text_jb.p ? text_jb.p : "{}");
    df_jbuf_raw(rpc_out, "}]}}");
    df_jbuf_free(&text_jb);
}

static int handle_rpc_request(df_core_ctx_t *core, df_code_intel_ctx_t *ci_ctx,
                              const df_jval_t *req,
                              df_jbuf_t *rpc_out, int *out_should_exit)
{
    const df_jval_t *id_val;
    int has_id;
    const char *method;
    const df_jval_t *params;

    if (!req || req->type != DF_JSON_OBJECT) {
        build_rpc_error(rpc_out, NULL, -32600, "Invalid Request: expected JSON object");
        return 1;
    }

    id_val = df_json_get(req, "id");
    has_id = (id_val != NULL);
    method = df_json_str(req, "method", "");
    params = df_json_get(req, "params");

    if (!method[0]) {
        if (!has_id) return 0;
        build_rpc_error(rpc_out, id_val, -32600, "Invalid Request: missing method");
        return 1;
    }

    if (strcmp(method, "notifications/initialized") == 0 ||
        strcmp(method, "initialized") == 0 ||
        strncmp(method, "notifications/", 14) == 0) {
        if (!has_id) return 0;
        df_jbuf_raw(rpc_out, "{\"jsonrpc\":\"2.0\",\"id\":");
        append_rpc_id(rpc_out, id_val);
        df_jbuf_raw(rpc_out, ",\"result\":{}}");
        return 1;
    }

    if (strcmp(method, "exit") == 0) {
        *out_should_exit = 1;
        return 0;
    }

    if (!has_id) {
        /* JSON-RPC 2.0 notification produces no response */
        return 0;
    }

    if (strcmp(method, "initialize") == 0) {
        df_jbuf_raw(rpc_out, "{\"jsonrpc\":\"2.0\",\"id\":");
        append_rpc_id(rpc_out, id_val);
        df_jbuf_raw(rpc_out, ",\"result\":{\"protocolVersion\":\"2024-11-05\","
                             "\"capabilities\":{\"tools\":{},\"resources\":{}},"
                             "\"serverInfo\":{\"name\":\"doomforge\",\"version\":");
        df_jbuf_str(rpc_out, DOOMFORGE_VERSION);
        df_jbuf_raw(rpc_out, "}}}");
        return 1;
    }

    if (strcmp(method, "ping") == 0 || strcmp(method, "shutdown") == 0) {
        df_jbuf_raw(rpc_out, "{\"jsonrpc\":\"2.0\",\"id\":");
        append_rpc_id(rpc_out, id_val);
        df_jbuf_raw(rpc_out, ",\"result\":{}}");
        return 1;
    }

    if (strcmp(method, "tools/list") == 0) {
        df_jbuf_raw(rpc_out, "{\"jsonrpc\":\"2.0\",\"id\":");
        append_rpc_id(rpc_out, id_val);
        df_jbuf_raw(rpc_out, ",\"result\":{\"tools\":");
        df_jbuf_raw(rpc_out, k_mcp_tools_list_json);
        df_jbuf_raw(rpc_out, "}}");
        return 1;
    }

    if (strcmp(method, "tools/call") == 0) {
        handle_tools_call(core, ci_ctx, id_val, params, rpc_out);
        return 1;
    }

    if (strcmp(method, "resources/list") == 0) {
        handle_resources_list(core, id_val, rpc_out);
        return 1;
    }

    if (strcmp(method, "resources/read") == 0) {
        handle_resources_read(core, id_val, params, rpc_out);
        return 1;
    }

    build_rpc_error(rpc_out, id_val, -32601, "Method not found");
    return 1;
}

int df_mcp_run_stdio(const char *doom_root, const char *mods_root)
{
    int fd_in = _fileno(stdin);
    int fd_out = _fileno(stdout);
    df_core_ctx_t core;
    df_code_intel_ctx_t *ci_ctx = NULL;
    df_diag_list_t boot_diags;
    mcp_rx_t rx;
    int should_exit = 0;

    if (fd_in >= 0) _setmode(fd_in, _O_BINARY);
    if (fd_out >= 0) _setmode(fd_out, _O_BINARY);

    df_diag_list_init(&boot_diags);
    df_core_init(&core, doom_root, mods_root, &boot_diags);
    df_code_intel_init(&ci_ctx, &core, &boot_diags);
    mcp_rx_init(&rx);

    while (!should_exit) {
        char *msg = NULL;
        size_t msg_len = 0;
        int framing = MCP_FRAME_NDJSON;
        int r = mcp_read_message(fd_in, &rx, &msg, &msg_len, &framing);
        df_jbuf_t resp;
        df_jval_t *parsed;
        char parse_err[128] = "";

        if (r <= 0) {
            free(msg);
            break;
        }

        df_jbuf_init(&resp);
        parsed = df_json_parse(msg, msg_len, parse_err, sizeof(parse_err));
        free(msg);

        if (!parsed) {
            build_rpc_error(&resp, NULL, -32700, parse_err[0] ? parse_err : "Parse error");
            if (resp.p && !mcp_write_response(fd_out, framing, resp.p, resp.len)) {
                df_jbuf_free(&resp);
                break;
            }
        } else {
            int emit = handle_rpc_request(&core, ci_ctx, parsed, &resp, &should_exit);
            df_json_free(parsed);
            if (emit && resp.p) {
                if (!mcp_write_response(fd_out, framing, resp.p, resp.len)) {
                    df_jbuf_free(&resp);
                    break;
                }
            }
        }
        df_jbuf_free(&resp);
    }

    mcp_rx_free(&rx);
    df_code_intel_shutdown(ci_ctx);
    df_core_shutdown(&core);
    df_diag_list_free(&boot_diags);
    return 0;
}
