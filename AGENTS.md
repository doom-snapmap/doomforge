# Doomforge

Standalone mod creation IDE, asset compiler, 7-layer offline idTech 6 verifier, D3D11 `.rp` render-sheet oracle, and headless AI/MCP suite for **DOOM (2016) SnapMap**.

## Ground rules

- **Clean-room only.** Never commit copyrighted game assets, extracted archives, or proprietary decompilations. Cross-game importers read strictly from the end-user's own local game installations at runtime.
- **No binaries in Git.** Build outputs (`*.exe`, `*.dll`, `*.obj`, `*.lib`, `*.pdb`, `*.zip`) are gitignored; CI builds everything from source and refuses committed binaries.
- **Pure 7-bit ASCII source.** Keep `.c`, `.h`, `.cpp`, `.js`, `.css`, `.html`, and `.ps1` files pure 7-bit ASCII so PowerShell 5.1 and MSVC `cl.exe` never misread BOM-less UTF-8.
- **Never use emojis** and never add AI/LLM generated-by attribution anywhere in code, docs, or commits.
- **Zero end-user Python/pip setup.** Core `doomforge.exe` compiles with Visual Studio 2022 C++ Build Tools (`build.ps1`) and runs standalone on Windows 10/11 x64 using system WebView2 and D3D11 (`WARP` fallback on headless CI).
- **Strict standalone isolation.** Doomforge has zero Workshop/Mod Store publishing surface and zero cross-process named pipes into or out of Snapmap+ (`Open in Doomforge`, `Reload in DOOM`, `publish`, `livelink`, `dap`). The sole boundary between Doomforge and Snapmap+ is a Format-2 mod folder on disk (`New Mod...`, `Open Mod...`, `Save`, `Save Mod As...`).
- **Keep the agent skill in sync.** Whenever an MCP tool or CLI verb is added, renamed, or removed in `src/cli/`, update `snaphak-re/.agents/skills/doomforge/SKILL.md` in lockstep (enforced by `snaphak-re/tests/test_doomforge_skill_sync.py`).
- **Zero-drift runtime parity.** Always compile Rule-46 mod packaging (`modbundle`, `SH_MB_RULES = 46`), SDK compilers (`sdk*`, `modlook`, `modprog`), unit slicing (`modunit`), 7-mode serving parity (`modserve` with `-DSH_MODSERVE_PURE`), archive indexing (`archive_index`, `modstock`), BCN/HDP decoders, and embedded Lua 5.4 from the vendored `third_party/snapmap_format` slice (synced via `tools/sync_format_sdk.ps1`). Never fork or duplicate `snapmap-plus` builder rules.

## Commit format

Follow `snapmap-plus`'s contributing rules: imperative subject line (no `<scope>:` prefix), followed by 1 to 3 short prose sentences (`<= 80` words) stating what changed and why. Push directly to `main` after `build.ps1` and `tests/run-tests.ps1` pass.

## Architecture overview

- `third_party/snapmap_format/` -- vendored pure Format-2/SDK/Lua 5.4/Zstd C slice and shared Studio UI tokens (`studio.css`, `decl_language.js`, `schema_slice.js`, `typed_inspector.js`, `page_keys.js`), synced via `tools/sync_format_sdk.ps1` with zero Git submodules.
- `third_party/{cgltf,ufbx,stb,tinyexr,bc7enc_rdo,idjxr}/` -- vendored permissive single-file C/C++ codecs.
- `src/core/` -- `libsnapmap_core` warm-archive wrapper, `.studio/` workspace authority, comment-preserving Concrete Syntax Tree (CST) parser & 3-way structural merger (`cook-state.json`), and transactional `undo.journal` + named-pipe co-editing bus.
- `src/cook/` -- unified native DOOM 2016 compilers (`model/`, `image/`, `world/`, `light/`, `audio/`, `swf/`).
- `src/audit/` -- unified sidecar-free 7-layer offline idTech 6 build-check (`< 600 ms` cold / `< 150 ms` warm) with machine-applicable `suggested_fixes`.
- `src/sim/` -- embedded C Lua 5.4.9 engine-parity & 2-peer Host/Client co-op chaos simulator coupled to skeletal `.bmd6anim` poses.
- `src/render/` -- D3D11 + `WARP` 7-`.rp` HLSL SM5 shader renderer (`DirectComposition` interactive viewport + `15-80 ms` offscreen `render-sheet` PNG/JSON oracle + exact-alpha `bake-icon`).
- `src/importers/` -- clean-room local game archive importers (`stock2016`, `eternal`, `darkages`, `doom3`, `codwaw`) populating `.studio/` projects.
- `src/mounts/` -- s&box-style Game Mount registry (`df_mounts.h`, `mnt_registry.cpp`) discovering `mounts/*/mount.json`, resolving local installs via `.local/local-paths.md` and Steam VDF, enumerating packages/packs, and invoking recipe builds gated by native audit + co-op sim.
- `mounts/` -- modular, community-contributable Game Mounts (`doom2016`, `doom_eternal`, `doom_dark_ages`, `doom3`, `cod_waw`) over source-neutral `mounts/sdk/` (see `mounts/README.md`).
- `src/cli/` -- headless `--json` CLI (`init`, `inspect`, `patch`, `undo`, `save-as`, `mount`, `import`, `cook`, `build`, `audit`, `sim`, `episode`, `sandbox`, `vscript`, `worldedit`, `compose`, `code-intel`, `frontier`, `tune`, `render-sheet`, `bake-icon`, `convert <17-shims>`) and resident `doomforge mcp` JSON-RPC 2.0 server (`27` tools).
- `src/ui/` -- Win32/C++20 WebView2 desktop IDE host and 8 native visual authoring workbenches.
- `integrations/` -- Blender `4.2-5.3+` live-sync extension (`io_snapmap_studio`) and TrenchBroom `GameConfig.cfg` + `SnapmapPlus.fgd`.
