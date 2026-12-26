/* df_cli.h -- Doomforge CLI verb dispatcher, 17 snapmap-converters shims, and MCP stdio server. */
#ifndef DF_CLI_H
#define DF_CLI_H

#ifdef __cplusplus
extern "C" {
#endif

int df_cli_run(int argc, char **argv);
int df_cli_run_convert_shim(int argc, char **argv);
int df_mcp_run_stdio(const char *doom_root, const char *mods_root);

#ifdef __cplusplus
}
#endif

#endif /* DF_CLI_H */
