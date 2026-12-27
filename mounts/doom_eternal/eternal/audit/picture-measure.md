# Measuring effect pictures

`doomforge audit picture <demon> ...` writes each compared particle stage's uniform-patch bloom response and the full stored declaration of every native GPU stage in `picture.json`. The bloom row gives the pre-blur bright pass, the display result for a constant patch with a unit-gain filter, and the display result with bloom disabled. A GPU stage records its enclosing particle bounds separately from the stage's bounds. The `implicit_parameters` member names every absent native GPU parameter from the repository's reflected `idParticleStage` schema. The engine supplies those defaults.

For measured pictures, run the following from the research checkout.

```powershell
python -m doomforge.eternal.audit picture measure observations.json --out measured.json
```

The input has an `observations` array. Each entry has a `kind`, a descriptive `name` and the fields below. File paths resolve against the input file's directory. Use an identical camera, viewport, exposure and scene for each frame pair. Pixel rectangles use left, top, right and bottom coordinates, with the last two exclusive.

| Kind | Required input | Measurement |
|---|---|---|
| `census` | `seq` frame directory, `events` recording, `pass` file from `census-mod --pass N` | One row at each active frame for each mapped marker. Optional `game_ms: [first, last]` limits the time interval. Rows include coverage, pixel count, box and centroid. A shared marker reports its stage indices together. Overlapping particles with the same marker report ambiguity. The marker's colour identifies the stage. |
| `bloom` | `game` (`2016` or `eternal`), three-channel `scene_hdr` and `blurred_hdr` samples | Native composite, exposure, filmic curve and sRGB. The optional `ratio` defaults to 0.03 and `exposure` to 1. |
| `bloom`, spatial input | `game`, `scene_file` (linear RGB NumPy array), `kernel` (effective post-filter impulse response as an odd-sized 2-D NumPy array), integer `downsample` and `xy` sample positions | Five rotated bilinear taps and the game's bright pass at the reduced grid. The effective response is convolved and sampled at the requested full-resolution positions before compositing. The kernel retains its supplied gain. Optional `threshold` overrides the game default. A spatial comparison needs the kernel for the chosen renderer and environment. |
| `scorch-reference` | Eternal `inventory`, impact-effect name `source`, emitted `file`, list of keys for each `source_surface` and `port_surface`, surface `sample` | Source colour decode and both packed tints. Estimates the two surface shaders' outgoing emissive HDR with the supplied `under_hdr`, `decal_albedo`, `opacity`, `angle_weight` and `time_weight`. These are the effective post-texture samples and blend weights. |
| `scorch` | `before`, `roi`, `frames` and `control` (`before-impact` or `emissive-off`) | Coverage, bounding box and summed positive RGB change across the registered crop. A matched glow-off view isolates emission. A before-impact view measures the entire decal change. |
| `ribbon` | `before`, `roi`, `frames`, oriented `axis` (`x`, `-x`, `y` or `-y`), `bins` | Colour and population along the projected trail, including empty bands and expired frames. Label birth, full age and expiry from the recording. A band corresponds to particle age when the trial establishes travel direction and speed. |
| `gpu` | Native particle declaration `file` | Complete explicitly stored GPU stage trees and particle bounds. The result includes resource names, vector fields and other authored fields whether or not the CPU picture model implements them. |

For scorch and ribbon, `frames` is a list such as `[{"phase":"full","file":"full.png"},{"phase":"expired","file":"expired.png"}]`. Optional `rise` sets the strict minimum increase in any RGB channel to count a changed pixel, in 8-bit display codes. The summed positive RGB change covers the entire crop. Compare like phases and thresholds across the renderers.
