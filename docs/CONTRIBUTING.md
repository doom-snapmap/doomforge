# Contributing to Doomforge

Thank you for contributing to **Doomforge**. Please read and follow these ground rules before opening a pull request or pushing commits so every build remains clean-room, deterministic, and warning-free.

---

## 1. Non-Negotiable Ground Rules

1. **Clean-Room Only:**
   - Never commit copyrighted game assets, extracted archive chunks, `.bimage`/`.mega2`/`.bmodel`/`.bmd6model`/`.wem`/`.bnk`/`.bswf` rips, or proprietary decompilations.
   - Local cross-game importers (`src/importers/`) must read strictly from the end-user's own legitimately installed local game directories at runtime, redistributing zero game bytes.
2. **Zero Binaries in Git:**
   - Build outputs (`*.exe`, `*.dll`, `*.lib`, `*.obj`, `*.pdb`, `*.zip`) and cooked binary assets are forbidden in tracked files.
   - Test suites must synthesize any binary fixtures in `%TEMP%` at test runtime and delete their temporary folders before exiting.
   - Tool icons or TrenchBroom proxy textures must be generated procedurally at install/package time (`install_trenchbroom.ps1`), never committed as binary `.png` files.
3. **Pure 7-Bit ASCII Across All First-Party Files:**
   - Every first-party `.c`, `.h`, `.cpp`, `.hpp`, `.js`, `.css`, `.html`, `.ps1`, `.md`, `.yml`, and `.json` file outside `third_party/` must contain strictly 7-bit ASCII bytes (`0x00 .. 0x7F`, no byte `> 127` and no UTF-8 BOM).
   - This guarantees Windows PowerShell 5.1 and MSVC `cl.exe` parse every script, string literal, and doc identically across locales.
   - Never use emojis, smart quotes, Unicode box-drawing characters (use `+--`, `|--`, `\--`), or Unicode arrows (use `->`, `<-`, `<=`, `>=`).
   - Never add AI, LLM, or `Generated-by` attribution in commits, pull requests, comments, headers, or documentation.
4. **Respect the Snapmap+ Product Boundary & `libsnapmap_core` Submodule:**
   - Do not fork or duplicate Rule-46 packaging (`modbundle`), SDK compilers (`sdk*`, `modlook`), unit slicing (`modunit`), serving rules (`modserve`), carrier parsing (`map_carrier`, `modmanifest`), or budget accounting (`budget_table`) inside `src/`. Always link them from `third_party/snapmap_format` (synced via `tools/sync_format_sdk.ps1`).
   - Keep Workshop browsing, Ed25519 publishing keys, mod enable/disable toggles, and map-entity timelines inside **Snapmap+ Studio** (`snapmap-plus`); Doomforge owns standalone offline mod authoring, asset cooking, visual/offline verification, and Live-Link/DAP client workflows.
5. **Prefix New Subdirectory Translation Units Uniquely:**
   - `build.ps1` compiles all C sources into `build\obj\df_c\` and all C++20 sources into `build\obj\df_cpp\`. Give `.c`/`.cpp` files distinctive subsystem prefixes (for example `dflv_*.cpp`, `dfep_*.cpp`, `wbwd_*.cpp`, `lgt_*.cpp`) so object filenames never collide across subdirectories.

---

## 2. Building, Testing & Packaging

### Incremental MSVC Build (`build.ps1`)

Requires Windows 10/11 x64 and Visual Studio 2022 Build Tools (`cl.exe`, `lib.exe`, Windows 10/11 SDK). No CMake, Ninja, or Python environment is needed to build `doomforge.exe`:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File build.ps1
```

`build.ps1` auto-discovers `src\**\*.c` and `src\**\*.cpp`, fetches and SHA-256-verifies the pinned `Microsoft.Web.WebView2` NuGet SDK (`1.0.4078.44`) into `build\webview2sdk\`, archives `build\obj\doomforge_lib.lib`, and links `build\doomforge.exe` at `/W3` (`/we4013` on C). Keep compiler warnings at **zero**.

### Running the Test Suite (`tests\run-tests.ps1`)

`tests\run-tests.ps1` invokes `build.ps1`, compiles every `tests\*_test.c` and `tests\*_test.cpp` executable against `doomforge_lib.lib`, and runs them sequentially:

```powershell
# Run the full offline test suite (all suites must pass on machines without DOOM 2016 installed)
powershell -NoProfile -ExecutionPolicy Bypass -File tests\run-tests.ps1

# Run a single suite during iteration
powershell -NoProfile -ExecutionPolicy Bypass -File tests\run-tests.ps1 -Only episodes_livelink_sandbox_test

# Optional: pass a local DOOM 2016 executable/install for extended stock-archive tests
powershell -NoProfile -ExecutionPolicy Bypass -File tests\run-tests.ps1 -Doom "D:\SteamLibrary\steamapps\common\DOOM\DOOMx64vk.exe"
```

### Checking Pure 7-Bit ASCII & Binary Hygiene Locally

Run the exact CI hygiene check from `.github/workflows/ci.yml` before committing:

```powershell
$binExts = @(".exe", ".dll", ".lib", ".obj", ".pdb", ".zip", ".bimage", ".mega2", ".bmodel", ".bmd6model", ".wem", ".bnk", ".bswf")
foreach ($rel in @(git ls-files)) {
    if ($rel -like "third_party/*") { continue }
    $ext = [IO.Path]::GetExtension($rel).ToLowerInvariant()
    if ($binExts -contains $ext) { throw "Forbidden binary: $rel" }
    if ($ext -in @(".c", ".h", ".cpp", ".hpp", ".js", ".css", ".html", ".ps1", ".md", ".yml", ".json")) {
        foreach ($b in [IO.File]::ReadAllBytes((Join-Path $PWD.Path $rel))) {
            if ($b -gt 127) { throw "Non-ASCII byte ($b) in $rel" }
        }
    }
}
```

### Portable Distribution Packaging (`package.ps1`)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File package.ps1
```

Assembles `dist\doomforge\` containing `doomforge.exe`, `WebView2Loader.dll`, `LICENSE`, `README.md`, `integrations\blender\io_snapmap_studio.zip`, `integrations\trenchbroom\DOOM2016_SnapmapPlus\`, and `SHA256SUMS.txt`.

---

## 3. Commit Message Style

Follow the concise prose commit format shared with `snapmap-plus`:

- **Subject line:** Imperative mood, capitalized, no trailing period, and **no `<scope>:` prefix** (for example: `Add multi-map episode continuity auditor and pre-gated Live-Link client`).
- **Body:** Blank line followed by **1 to 3 short prose sentences (`<= 80` words total)** explaining what changed and why. Do not put bullet lists, checklists, labeled fields, or test counts in the commit body.
