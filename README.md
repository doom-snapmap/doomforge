# Doomforge

**Doomforge** (`doomforge.exe`) is the standalone mod creation IDE, asset compiler, offline idTech 6 build-check verifier, offscreen 3D render-sheet oracle, and headless AI/MCP suite for **DOOM (2016)** and **Snapmap+**.

It unifies interactive visual authoring for humans and deterministic headless CLI / Model Context Protocol (`doomforge mcp`) automation for AI agents over one shared Rule-46 mod folder + `.studio/` non-destructive project format, with zero Python or external SDK installation required.

## Build & Test

Requires 64-bit Windows 10/11, Visual Studio 2022 Build Tools (Desktop development with C++), and Node.js 22.13+ (for JavaScript and headless Edge UI tests):

```powershell
git clone --recurse-submodules https://github.com/doom-snapmap/doomforge.git
cd doomforge
powershell -NoProfile -ExecutionPolicy Bypass -File build.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File tests\run-tests.ps1
```

## License

MIT License (see [LICENSE](LICENSE)). Vendored third-party libraries under `third_party/` retain their respective permissive MIT, BSD-2-Clause, and Public Domain / Unlicense notices. No copyrighted game assets are included.
