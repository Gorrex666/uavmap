# uavmap 0.5: run locally as much as possible

Status: **built in 0.5** (items 1-6). Item 7 (Open Buildings pack) and the "for later" options
are not built. Differences from this plan: the packed outlines and grid index are made at the
first check after an import (kept in `city_edges.npz`), not during the import; route samples
still use shapely for the route check (it was never the slow part); presets use `full_km` and
Custom's route samples follow its ray step (rays sit on route samples).

Plan as written, before building: Based on uavmap 0.45 (`analysis.py`,
`city.py`, `build_city.py`, `app.py`, `static/app.js`). Updated 2026-12-02.
- Ray engine prototype (numpy + OpenCL kernel): [prototypes/batch.py](prototypes/batch.py).
- Adaptive ray spacing (item 4b), maths and test: [ADAPTIVE_RAYS.md](ADAPTIVE_RAYS.md),
  prototype [prototypes/adaptive.py](prototypes/adaptive.py).
- How to run the prototypes: [README.md](README.md).

## Review and test results (2026-12-02)

Tested in a cloud sandbox (2 processor cores, no graphics card; OpenCL through PoCL, which
runs OpenCL on the processor) with synthetic Buenos-Aires-like city data imported with the
real `build_city.py`: a 3 x 3 km area (24,482 buildings) and a 10 x 10 km area (268,340
buildings; 115 m blocks, 8-12 m lots, 15% L-shaped, one lot in five 40-120 m tall). Earth
Engine was not used (fake bins, as `--fake-obstacles`), so nothing here measures the Earth
Engine wait.

| What | Result | Plan change |
|---|---|---|
| Array ray maths vs shapely (`City.ray_profile`) | **Identical** on 5,000 rays / 2.77 million building hits, 64-bit. | Item 3 confirmed: exact, not a raster. |
| OpenCL kernel, 64-bit (double) | **Identical** to shapely; 5,000 rays in 0.26 s (PoCL, 2 cores) vs shapely 12.9 s. | Item 3 confirmed. |
| OpenCL kernel, 32-bit (single) | 1 mm typical, but 5 of 2.77 million building hits differ: walls almost parallel to the strip edge (15 m to the side), up to 7.9 m along the ray. | **Default `gpu_precision = double`.** Cost is small (0.26 s vs 0.17 s). |
| Ray maths in numpy, one ray at a time | Same speed as shapely (0.41 s vs 0.39 s, 600 rays). | Plan claim "faster on the processor alone" was **wrong**. |
| Ray maths in numpy, all rays at once | 1.7-2.5x faster than shapely. | The processor path must batch all rays. |
| OpenCL on the processor (PoCL) | 30-50x faster than shapely, no graphics card. | **Allow OpenCL processor devices** too (plan said ignore them). |
| Where the time goes after that | Finding candidate buildings (shapely tree, 5.4 s) and unpacking polygons (1.8 s) for 5,000 long rays. Ray maths 0.26 s. | Store the packed edges and a grid index at import; candidate search in the engine (item 3). |
| Whole 0.45 pipeline, city data, 10 km route | HIGH: 1.5 s; buildings part only, 2 cores. | The city part is not the slow part today; the Earth Engine wait (item 1) is the big win. |
| Planned 5 m presets, same pipeline (shapely engine) | Low 5 km 1.9 s, Mid 10 km 4.0 s, High 15 km 6.6 s, 2 cores. | 5 m everywhere is affordable even without a graphics card. |
| Line-of-sight result size | 0.45 HIGH 10 km: **56 MB** JSON. 5 m Mid 10 km: **116 MB**, High 15 km: 185 MB. City profile only, compact, gzip: **0.8 MB**. | **New: compact result format** (item 4). |
| Radio link maths in the page (node, same code as `app.js`) | 5 m Mid 10 km: 58,000 link calls, 0.8 s. | OK; keep in the page. Re-check on a field notebook. |
| Ray choice in 0.45 (`make_rays`: every k-th route sample) | A route 0.5% longer than the cap (5.03 km on a 5 km preset) gets rays every **10 m, not 5 m**; 24.9 km on a 25 km preset: 2,511 rays instead of ~5,000. | **New: choose rays by distance** (item 4). |
| **Adaptive ray spacing** (rays by view change from home) | High / far flights: 24-50% of the rays; low / close flights: all rays. Worst error vs a ray every 5 m: 0.4 dB optimistic (link loss). A first version without the "aircraft among buildings" rule was 6.4 dB optimistic on a low flight; fixed. | **New item 4b** ([ADAPTIVE_RAYS.md](ADAPTIVE_RAYS.md)). |
| Line of sight off | `/api/los` is already a separate request; the page already handles "no line of sight yet". | Item 6 confirmed: page change only. |
| Cache key | Already includes preset values. | Custom confirmed. |
| Workers | Get the preset name and look it up themselves. | Custom must pass values (already in plan). |
| Earth Engine outside the city | `query_los_ee()` bins with the growing formula; fixed 5 m bins in the city would not match. | **Same fixed bins in Earth Engine too** (item 4). |

Not tested here (needs real machines): real graphics cards (NVIDIA, AMD), Windows, PyOpenCL
inside the PyInstaller build, Earth Engine timings, real Tejido Urbano data.

## Release focus

0.5 = do as much as possible on the computer, with Earth Engine only as a backup:
1. **Local ground inside the city** (no Earth Engine wait for city flights). Setting `[earthengine] inside_city`.
   **Biggest expected gain.**
2. **Several city datasets with priorities** (merged at import).
3. **Ray engine rewritten as array maths**, all rays at once, on the processor or on **any
   OpenCL device (NVIDIA, AMD, Intel graphics card, or the processor)**. Setting `[performance] ray_device`.
4. **5 m precision along the whole flight plan**, with presets that differ by **how long a
   route they keep at full 5 m detail**: Low 5 km, Mid 10 km, High 15 km, Extreme 25 km,
   plus a **Custom** preset set in `config.ini [custom_preset]`. Rays chosen by distance;
   compact result format. Setting `[performance] gpu_precision`.
   - **4b. Adaptive ray spacing**: more rays where the view from home changes fast and
     buildings can reach the line, fewer where they cannot. Settings `[performance]
     adaptive_*`. Details: [ADAPTIVE_RAYS.md](ADAPTIVE_RAYS.md).
5. **Route size guide and a dynamic timer** in the precision menu and while checking.
6. **Option to not calculate rays** (route check only). Setting `[performance] line_of_sight`.
7. Optional, same release if time allows: **Open Buildings pack for the city** (backup works offline too).

## Decisions so far

- Flights rarely go outside the city data. City data is the main source (very precise);
  Open Buildings stays only as a backup.
- The Open Buildings compare / "highest" views are not used.
- Every new behaviour is a `config.ini` setting with a note, and documented.
- Several city datasets: merged at import time (one database at run time).
- Graphics card: optional, never required; must work on NVIDIA and AMD with one code path.
- **Usable precision = 5 m.** Every fixed preset works at 5 m (rays, bins, route samples).
  The presets differ only by the route length they keep at full 5 m detail:
  **Low 5 km, Mid 10 km, High 15 km, Extreme 25 km.**
- **Custom** preset after Extreme: every parameter set in `config.ini [custom_preset]`.
- **Adaptive rays**: ray density follows how fast the view from home changes and whether
  buildings can reach the line (low / close / sideways = dense, high / far / straight
  away = sparse).
- Suggested time target: about **30 s** on a field notebook; the dynamic timer shows the
  real estimate for each preset on this computer.
- The timer is **dynamic**: estimate before the check, live remaining time during it,
  learned from this computer's past checks.
- The rays can be switched off: route check only, line of sight calculated later on request.

---

## How it works today (0.45)

Two Earth Engine calls per mission, both in `analysis.py`:

| Step | Function | What Earth Engine does |
|---|---|---|
| Route check | `query_route()` | Max obstacle and ground along each route strip |
| Line of sight | `query_los_ee()` | For every ray (up to 1200 on HIGH): max obstacle and ground per distance bin |

The page sends them as two separate requests (`/api/analyze` and `/api/los`, see
`analyze()` in `static/app.js`), started together. Results are cached per mission in
`missions/`; the cache key already includes the preset's values, not just its name
(`app.py`), so changed values never reuse old results.

Images from `layers()`: `obstacle` (Copernicus GLO-30 + Open Buildings 2.5D heights) and
`ground` (FABDEM default, or Copernicus).

Local already:
- **City buildings**: `city_buildings.sqlite` (precise footprints and heights), one dataset;
  Import replaces it.
- **City ground**: `city.fetch_ground()` downloads the ground for the whole city once
  (`city_ground_<fabdem|copernicus>.npz`, ~25 m grid; source is 30 m).
- **City rays**: `City.ray_profile()` in worker processes (one per core). Per ray: STRtree
  search, then shapely turns every candidate building into the ray's frame and clips it to
  the strip rectangle (`clip_by_rect`), then keeps the start/end along the ray. Workers get
  the preset by name (`los_part(preset, ...)` then `set_preset()`).
- **Radio link** (Deygout diffraction, link margin, "lost below" / "full signal from"
  altitudes): worked out in the page (`linkProf()`, `linkFloor()` in `static/app.js`) from
  the profiles of every ray.

Inside full city coverage (`cov == 2`) `build_profiles()` uses only Earth Engine's ground,
not its Open Buildings value. So for city flights Earth Engine only gives ground heights
that are already on disk.

Presets today:

| | LOW | MID | HIGH |
|---|---|---|---|
| Route sample `step_m` | 7.5 m | 5 m | 3 m |
| Route sample cap `max_pts` | 1200 | 2000 | 3500 |
| Ray every `los_step_m` | 25 m | 15 m | 10 m |
| Ray cap `los_max_rays` | 400 | 700 | 1200 |
| Strip half width `los_half_w` | 10 m | 12 m | 15 m |
| Bin growth `los_bin_grow` (bins 5 m at the ends) | 1.05 | 1.035 | 1.025 |
| Earth Engine pixel `scale` / `los_scale` | 4 m | 3 m | 2 m |
| Full detail up to (route length) | 9 km | 10 km | 10.5 km |

### How far 0.45 is from 5 m

1. **Ray spacing along the route**: 25 / 15 / 10 m, and wider still on long routes (caps).
2. **Bins along each ray grow towards the middle** (`bin_of()`): 5 m only near home and
   near the route; width = about 2.5-5% of the distance to the nearer end:

| Distance from the nearer end of the ray | LOW bin | MID bin | HIGH bin |
|---|---|---|---|
| 100 m | 5 m | 4 m | 3 m |
| 500 m | 25 m | 18 m | 12 m |
| 1 km | 49 m | 35 m | 25 m |
| 3 km | 149 m | 102 m | 75 m |

---

## 1. Local ground inside the city

- Route points and ray bins fully inside city coverage: ground = max of the local ground
  grid cells in the strip; no Earth Engine.
- Outside or at the edge of city coverage: Earth Engine as today, only for those rays.
- Fall back to Earth Engine everywhere when: no city data, no ground file, or the file does
  not cover the area (`ground_covers()`).
- With `local`, the page says plainly that Open Buildings was not checked inside the city
  (never shown as "clear"). If the Open Buildings pack (item 7) exists, use it instead.
- Terminal line also says how many rays / points used local ground and how many went to
  Earth Engine. Saved missions store which mode checked them.
- Note for the docs: 5 m bins place buildings to 5 m, but ground heights come from 30 m
  data (~25 m grid). Ground between buildings is not 5 m detail; buildings are.

Setting (`config_layout.py`, section `[earthengine]`):

```
inside_city = local
```

> Where the route and the line of sight are inside the city building data:
> local = ground heights from the city ground file on this computer, no Earth Engine
> (fast, works offline; Open Buildings is not checked there unless the Open Buildings
> pack is downloaded). earthengine = ask Earth Engine everywhere, as before 0.5.
> Outside the city data Earth Engine is always used. The next check uses it, no restart.

Default `local`. Unknown value: `earthengine` plus a warning.

## 2. Several city datasets with priorities

Approach: **merge at import time**. The app keeps working with one `city_buildings.sqlite`,
so route check, line of sight, map tiles, ground file and item 1 do not change.

- Import gets **Add** (next to Replace). Each dataset has a name, a priority and its
  height / floors choices.
- The app keeps a copy of each imported source file (or its converted form) in
  `DATA/city_sources/`, plus a list with order and choices, so a new order is one
  click to rebuild.
- `build_city.py` merge: per coverage square (`CELL_DEG` = 0.0025°, about 230 x 280 m),
  keep the buildings of the highest-priority dataset that covers that square; drop the
  others there. One dataset per square, never both (no double buildings with two heights).
- Edge squares: where the top dataset only partly covers a square, the lower dataset's
  buildings that do not touch any top-dataset building fill the gaps. (Check on real data
  that this does not create doubles; if it does, keep one dataset per square only.)
- Coverage table stores which dataset won each square; the map credits list every
  dataset in use; tile cache key / `stamp` changes on every rebuild (already the case).
- Ground file: must cover all datasets together; re-download when the area grows
  (`ground_covers()` already detects it).
- Page, Building data box: list of datasets, up / down arrows, Remove each, Rebuild.
  Rebuild runs as a background job like Import today, with `swap_city()`.
- Optional setting for scripts: `[city] order = tejido, overture` (names), same as the arrows.
- The merge also writes the packed edges, grid index and roof grid for items 3 and 4b.

## 3. Ray engine as array maths, all rays at once

### Method (prototyped and tested)

- **At import** (`build_city.py`), store next to the buildings: all outline vertices as
  flat arrays, the index of each edge's end vertex, the first edge of each building, a
  grid index (building ids per ~50 m cell) and the tallest roof per cell (for item 4b).
  Unpacking polygons per check took 1.8 s of 7.4 s in the test; doing it once at import
  removes it.
- **Candidate pairs** (ray, building) for all rays at once from the grid index (walk the
  cells along each ray's strip). Shapely's tree query took 5.4 s for 5,000 long rays; this
  is now the slowest step, so it belongs in the engine (numpy, or a second OpenCL kernel).
- **Per pair**: turn the building's edges into the ray's frame, clip each edge to the strip
  rectangle 0..D x -w..w (Liang-Barsky), keep min / max along the ray; add rectangle corners
  inside the building (crossing number). A building counts only if a clipped edge's
  midpoint is strictly inside the strip or a corner is inside (= shapely's "area > 0").
- Result per building = (start, end, height), same as `ray_profile()` today.
- The route check (`strip_max`) and the graph line (`line_profile`) use the same engine.

### Devices

| Device | How | Tested speed (5,000 rays, 268k buildings, maths only) |
|---|---|---|
| OpenCL graphics card (NVIDIA, AMD, Intel) | `rays.cl` kernel through PyOpenCL | not tested here (no card) |
| OpenCL on the processor (PoCL, Intel CPU runtime) | same kernel | 0.26 s (2 cores) |
| numpy, all rays at once | same maths in arrays | 5.2 s (one core; split over cores) |
| shapely (0.45) | per ray | 12.9 s (one core) |

### Which graphics card library: OpenCL (one code for NVIDIA, AMD, Intel)

| Option | NVIDIA | AMD | Intel | Windows | Size | Double precision | Verdict |
|---|---|---|---|---|---|---|---|
| **PyOpenCL** (OpenCL C kernel) | yes | yes | yes | yes, pip wheel | < 1 MB; uses the OpenCL that comes with the card's driver | yes, on cards with `cl_khr_fp64` | **chosen** |
| CuPy (CUDA) | yes | no | no | yes | several hundred MB | yes | NVIDIA only |
| CuPy (ROCm) | no | yes, only cards ROCm supports | no | mostly Linux | large, needs ROCm installed | yes | too narrow |
| wgpu-py (Vulkan / DX12 / Metal) | yes | yes | yes | yes | ~5 MB | **no** (WGSL has no 64-bit floats) | no double mode |
| PyTorch (CUDA / ROCm) | yes | some | some | partly | GBs | yes | far too big |

Plan:
- One kernel in OpenCL C (`rays.cl`), run through PyOpenCL. Same kernel on every vendor.
- The numpy version of the same maths is the fallback and the reference for tests.
- PyOpenCL is small, so it can go in the normal Windows installer and in `.venv` on Linux.
  No CUDA or ROCm install needed: the card's normal driver brings OpenCL. On Linux some
  distros need a package (e.g. `ocl-icd`, `mesa-opencl-icd` / `rocm-opencl-runtime` for
  AMD, `nvidia-opencl-icd`); `1install.sh` can check with `clinfo`. `pip install
  pyopencl[pocl]` gives OpenCL on the processor on Linux (tested).
- OpenCL processor devices are allowed (they were 30-50x faster than shapely in the test).
- If no OpenCL device works, numpy is used, never an error.

### Settings (`config_layout.py`, new section `[performance]`)

```
ray_device = auto
gpu_name =
```

> ray_device: where the line-of-sight rays are worked out. auto = an OpenCL graphics card
> if one works (NVIDIA, AMD or Intel), else OpenCL on the processor, else plain processor
> maths. gpu = the graphics card only (else the processor, and the terminal says why).
> cpu = plain processor maths, no OpenCL. shapely = the 0.45 method (for comparison;
> removed later). The next check uses it, no restart.
>
> gpu_name: with several OpenCL devices, part of the name of the one to use (e.g. "RTX",
> "Radeon"). Empty = the fastest one found.

Start-up line and `--selftest`: `Rays: AMD Radeon RX 7800 XT (OpenCL 2.1, double: yes)` or
`Rays: processor, OpenCL (PoCL)` or `Rays: processor, numpy (no OpenCL found)`.

### What to expect

- City flights: today the city ray part is already only a few seconds (1.5 s for 0.45
  HIGH, 10 km, in the test). The Earth Engine wait (item 1) is the big gain. The new
  engine matters for the 5 m presets, Extreme, Custom and slow notebooks.
- A graphics card turns the ray maths into a fraction of a second; after that the
  remaining time is candidate search, `build_profiles()` and moving results between
  processes. Those must also be array-based (see item 4, Result format).
- Measure on 0.45 first: `Line of sight times: Earth Engine N s, buildings M s`.

## 4. 5 m precision along the whole flight plan; presets by route length

### The rule

Every fixed preset works at **5 m**:

- **Rays 5 m apart along the route** (plus one at every waypoint); with adaptive rays
  (item 4b) this becomes "5 m sideways and 1 m up/down wherever buildings can reach the ray".
- **Bins 5 m along the whole length of every ray**: fixed bins, not bins that grow towards
  the middle (`bin_of()` / `bins_of()` / `bin_ends()` and the bin-end code inside
  `build_profiles()` change to a fixed `bin_m`).
- **The same fixed bins in Earth Engine** (`query_los_ee()`, `per_ray`: bin =
  floor(distance / bin_m)), so rays that go to Earth Engine (outside the city) line up
  with the city bins in `build_profiles()`.
- **Route samples 5 m apart** for the route check.
- Strip half width (15 m) stays a safety width around the ray, not a precision setting.

### Choose rays by distance (fixes a jump found in testing)

0.45 takes every k-th route sample (`make_rays()`: k = max(round(los_step / sample step),
ceil(samples / cap))). With 5 m rays on 5 m samples, a route only 0.5% over the cap jumps
from k = 1 to k = 2: rays every 10 m instead of 5 m (tested: 5.03 km on Low gave 504 rays;
24.9 km on Extreme gave 2,511). For 0.5:
- ray spacing = max(los_step_m, route length / cap), and rays placed at those distances
  (nearest route sample, or interpolated), plus one at every waypoint;
- a route 1% over the cap gets rays 1% further apart, not twice as far;
- with adaptive rays (4b) the cap counts adaptive rays; if even those are over the cap,
  all the spacing limits grow by the same factor.

### 4b. Adaptive ray spacing

Summary (full maths, tests and settings in [ADAPTIVE_RAYS.md](ADAPTIVE_RAYS.md)):

- For each candidate ray, the **danger reach** = how far from home a roof (+ the radio's
  Fresnel zone + 2 m) can reach the line to the aircraft.
- Next ray when, inside that reach, the line would move more than **5 m sideways**
  (bearing change x reach) or **1 m up/down** (elevation change x reach); when the strips
  of neighbouring rays would stop overlapping; every 5 m of route when the aircraft itself
  is low among buildings; at most every 100 m; and at every waypoint.
- Tested against a ray every 5 m: 24-50% of the rays on high or far flights, 100% on low
  close ones, worst 0.4 dB optimistic.
- Rays are chosen for 50 m below the planned altitude, so the page's "lost below" and
  "full signal from" lines stay right down to there.
- Settings: `adaptive_rays`, `adaptive_vertical_m`, `adaptive_max_gap_m`,
  `adaptive_alt_margin_m` in `[performance]` (and in `[custom_preset]`).

### Presets: full 5 m detail up to a route length

| Preset | Full 5 m detail up to | Rays (max) | Route samples (max) | Tested time, shapely engine, 2 cores |
|---|---|---|---|---|
| **Low** | 5 km | 1000 | 1000 | 1.9 s (4.9 km) |
| **Mid (default)** | 10 km | 2000 | 2000 | 4.0 s (9.9 km) |
| **High** | 15 km | 3000 | 3000 | 6.6 s (14.9 km) |
| **Extreme** | 25 km | 5000 | 5000 | (not run at full rays; see the jump above) |
| **Custom** | from `config.ini` | from `config.ini` | from `config.ini` | |

(Times: buildings part only, uniform 5 m rays, fake Earth Engine bins, synthetic city;
real data and Earth Engine will differ. Adaptive rays reduce them on high flights.)

- **Longer than the preset's length** (counting adaptive rays): rays spread further apart.
  The check still runs, but the page marks it in orange, "12 km route: rays every 6 m (Mid
  keeps 5 m up to 10 km). High keeps 5 m.", and the result says "below 5 m". Never silent.
- Earth Engine pixel outside the city: 2 m on every fixed preset.
- Strip half width: 15 m on every fixed preset (proposal; the 0.45 HIGH value).
- `run_low.sh`, `run_mid.sh`, `run_high.sh`, new `run_extreme.sh` and `run_custom.sh`.
  `--preset` choices come from `PRESETS`, so CUSTOM must be in it before the argument parser runs.
- Old saved missions keep working; `OLD_NAMES` unchanged. Missions saved by 0.45 show
  "checked before 0.5: below 5 m" until checked again.

New `PRESETS` in `analysis.py` (proposal):

```python
PRESETS = {
    "LOW":     dict(full_km=5,  step_m=5, los_step_m=5, bin_m=5, los_half_w=15, scale=2, los_scale=2),
    "MID":     dict(full_km=10, step_m=5, los_step_m=5, bin_m=5, los_half_w=15, scale=2, los_scale=2),
    "HIGH":    dict(full_km=15, step_m=5, los_step_m=5, bin_m=5, los_half_w=15, scale=2, los_scale=2),
    "EXTREME": dict(full_km=25, step_m=5, los_step_m=5, bin_m=5, los_half_w=15, scale=2, los_scale=2),
    "CUSTOM":  {},   # filled from config.ini [custom_preset] on every check
}
# max_pts = full_km * 1000 / step_m ; los_max_rays = full_km * 1000 / los_step_m
```

### Custom preset

The last entry in the menu, after Extreme. Every value comes from `config.ini`, read on
every check (no restart).

```
[custom_preset]
full_km = 10
ray_step_m = 5
bin_m = 5
route_step_m = 5
half_width_m = 15
ee_pixel_m = 2
adaptive_rays = yes
adaptive_vertical_m = 1
adaptive_max_gap_m = 100
adaptive_alt_margin_m = 50
```

Notes:

> full_km: route length kept at full detail, in km. Longer routes spread the rays and
> samples further apart (the page says so). 1-100.
>
> ray_step_m: one line-of-sight ray every this many metres along the route (plus one at
> every waypoint); with adaptive_rays, the largest sideways move of the line where
> buildings can reach it. Smaller = finer and slower. 1-100.
>
> bin_m: size of each step along every ray, in metres: how precisely an obstacle is
> placed between home and the aircraft. 1-100.
>
> route_step_m: route check sample every this many metres (alerts and the graph). 1-100.
>
> half_width_m: half width of the strip checked around each ray and around the route,
> in metres. This is a safety width, not a precision setting: smaller can miss buildings
> beside the line. 1-50.
>
> ee_pixel_m: Earth Engine pixel size in metres, only used outside the city data (and
> everywhere with inside_city = earthengine). Open Buildings has 4 m real detail, so below
> 2 m adds nothing. 1-30.
>
> adaptive_*: as in [performance] (see ADAPTIVE_RAYS.md), for Custom only.

Rules:
- **Minimum 1 m** for `ray_step_m`, `bin_m`, `route_step_m` (was 0.5 m in the first plan).
  Reason from testing: 5 m Mid over 10 km already makes 116 MB of raw profiles; 0.5 m
  steps would be ~100x the work and data. Ground data is 30 m and Open Buildings 4 m, so
  below 1 m adds nothing real.
- **Work limit**: rays x bins (sum over rays of ray length / bin_m) above a limit (proposal
  50 million, ~10x Extreme) is refused before starting with a plain message ("Custom would
  check 180 million steps; the limit is 50 million. Use larger steps or a shorter
  full_km."). This is the only block; it protects the computer and the page from running
  out of memory.
- Values outside the range are clamped, with a warning in the terminal and in the line
  under the menu. Text that is not a number: default for that key, with a warning.
- Menu label shows the values: **"Custom: 2 m rays, 2 m bins, up to 8 km"**. Tooltip lists
  every value and says "set in config.ini [custom_preset]".
- If `ray_step_m`, `bin_m` or `route_step_m` is above 5, Custom is marked "below 5 m".
- Worker processes get the values, not the name (they would otherwise read their own
  copy; config.ini could change during a check). Do this for every preset.
- Cache: the key already includes the preset values. Saved missions store the values used.
- `/api/info` sends every preset's values so the page builds labels and the timer line.

### Result format (new, from testing)

Measured JSON for the line-of-sight result (`prof`: three profiles per ray, as
`[{"d":..,"H":..}]`):

| Case | Size |
|---|---|
| 0.45 HIGH, 10 km route | 56 MB (already today) |
| 5 m Mid, 10 km | 116 MB |
| 5 m High, 15 km | 185 MB |
| 5 m Mid, 10 km, city profile only, steps merged, `[d, H]` pairs to 0.1 m | 19 MB |
| same, gzip | **0.8 MB** |

For 0.5:
- Send and save only the profiles the page uses. With `inside_city = local` and the
  Open Buildings views unused, that is the city profile (`max` / `ob` only where the ray
  leaves the city or when asked).
- Compact form: per ray two arrays (distances, heights), rounded to 0.1 m; merge
  neighbouring bins with the same height (flat steps); never drop a peak, never move a
  building edge by more than the bin size.
- gzip the `/api/los` reply (`Content-Encoding: gzip`, the standard-library server can do
  it) and the saved `.los.json` (`.los.json.gz`).
- Between worker processes and the main process: numpy arrays, not lists of dicts
  (pickling ~100 MB of dicts is a large part of the time at 5 m).
- Alerts and clearances use full detail on the computer.
- Radio link maths stays in the page: tested in node with the same code as `app.js`,
  5 m Mid 10 km = 58,000 link calls in 0.8 s. Re-check on a field notebook's browser.
  Adaptive rays make this smaller too.

### Outside the city

- Inside the city (item 1) this is all local, so 5 m costs only computer time.
- Rays that leave the city still go to Earth Engine, with the same fixed bins. Earth
  Engine cost grows with the number of such rays (one job per ray) and much less with
  the bin size. Adaptive rays (4b) cut the count on high flights; outside the city the
  roof grid comes from the Open Buildings pack (item 7) or an assumed roof height.
- `query_los_ee()` sends every ray in one request today. At 5 m spacing a long flight
  outside the city could mean thousands of rays in one request: split into chunks (e.g.
  200 rays) and show "waiting for Earth Engine: chunk 3 / 12" in the timer.
- If that is too slow: option A (download the area once, compute locally) later.

### Precision of the numbers themselves

- Coordinates are metres from home. 32-bit (single) spacing: 0.06 mm at 1 km, 0.5 mm at
  5 km, 1 mm at 10 km, 2 mm at 25 km.
- **Tested**: single matched double to 1 mm in normal cases, but 5 of 2.77 million building
  hits differed: walls almost parallel to the strip edge, where a 1 mm change in the
  sideways position moves the start along the ray by up to 7.9 m. Double matched shapely
  exactly. The time difference was small (0.26 s vs 0.17 s).

```
gpu_precision = double
```

> Number size on the OpenCL device. double = 64-bit, same results as the processor
> (default). single = 32-bit, faster on gaming cards; can differ by a few metres for walls
> that run almost along the edge of the checked strip. If the device has no 64-bit
> support, single is used and the terminal says so.

## 5. Route size guide and dynamic timer

### a) Menu labels and tooltip

| Option label |
|---|
| Low: 5 m detail up to 5 km |
| Mid: 5 m detail up to 10 km (default) |
| High: 5 m detail up to 15 km |
| Extreme: 5 m detail up to 25 km (graphics card recommended) |
| Custom: (values from config.ini, e.g. "2 m rays, 2 m bins, up to 8 km") |

- Tooltip: "Every level works at 5 m. Pick the one that covers your route length; longer
  routes on a lower level get rays further apart. High flights need fewer rays (adaptive
  rays), so they fit more easily. Custom uses the values in config.ini [custom_preset].
  Time depends on this computer, the graphics card and how many buildings are near the
  route: see the estimate below."

### b) Dynamic timer

**Before the check** (line under the menu, updates as soon as the route, home, altitudes or level change):

> Route 7.2 km, farthest point 3.1 km from home.
> Mid: 5 m precision (1440 rays at 5 m → 410 adaptive rays).
> Estimated time on this computer: about 8 s (graphics card).

- Work size = number of rays (after adaptive choice, which is cheap and runs first), sum
  of ray lengths, bins, and buildings near the rays (quick server count from the grid index).
- Estimate = work size x seconds per unit, learned from past checks on this computer, per
  device, in `DATA/timing.json` (running average of the last ~10 checks; drop clearly
  wrong ones). Same units for every preset, Custom included.
- No past checks yet: "Estimated time: unknown until the first check" (or a rough
  built-in guess marked as a guess).
- Route longer than the level's length: orange line (item 4).
- Estimate above ~30 s: orange; above ~10 min: red. Never blocks (only the Custom work
  limit does).
- Extreme or a heavy Custom without a graphics card: orange "may take minutes on the processor".
- Line of sight off (item 6): route check time only, plus "Line of sight: off (about 8 s
  if calculated)".

**During the check** (today the page polls `/api/los_progress`: done / total / seconds):

> Line of sight: 212 / 410 rays · 4 s · about 4 s left

- Remaining time from the speed so far (weighted by ray length), blended with the start
  estimate so it does not jump; updated every second.
- Each stage gets its own part: ray choice, candidate search, rays, profiles, Earth Engine
  chunks, route check. With a graphics card the ray stage is short and the others
  dominate, so the progress must cover them too, not only rays.
- Much longer than estimated (e.g. 2x): say so plainly and keep going; stop works as today.

**After the check**: store the real time per stage in `timing.json`. Terminal line adds the
device, the level and the ray count (5 m and adaptive).

## 6. Option to not calculate rays

- The page already sends the line of sight as its own request (`/api/los`) next to the
  route check (`/api/analyze`), and already handles "no line of sight yet" (`LOS = null`,
  "not calculated yet" in the radio row). With line of sight off, `analyze()` simply does
  not send `/api/los` and does not start the line-of-sight pill. No server change.
- Page control next to the precision menu: a **Line of sight** switch, saved to
  `config.ini` like the map's aircraft button.
- With it off: result box "Line of sight: off" with **Calculate now** (one run, same level,
  with the timer); graph without the radio lines; radio row "not calculated (off)", never
  "clear"; waypoint edits re-check only the route; telemetry and alerts as normal.
- Saved missions: store whether line of sight was calculated; a saved line of sight is
  shown even with the switch off; switching on calculates what is missing.
- `--no-los` for one run (does not change config.ini).

```
line_of_sight = yes
```

> yes = work out the line of sight from home along the route with every check (rays).
> no = route check only: faster; the page shows "Line of sight: off" with a Calculate now
> button. Also switched with the Line of sight button next to Calculation precision.
> The next check uses it, no restart.

## 7. Optional: Open Buildings pack for the city

- Download the `obstacle` image for the whole city once, like the ground file
  (4 m ~ 25 MB, int16). Open Buildings has 4 m effective resolution, so 4 m is enough.
- With it, the Open Buildings backup and the page's Open Buildings source also work
  locally and offline inside the city; it also gives the roof grid for adaptive rays
  where the city data has no buildings.

## For later (not 0.5)

- **A.** Download `obstacle` + `ground` per mission area outside the city (computePixels,
  max 48 MB per request, split into tiles) and compute locally. Brings fast 5 m outside the city.
- **C.** No Earth Engine at all (raw GeoTIFFs; reprojection libraries are heavy for Windows).
- **D.** Parallel Earth Engine requests (small, quota-limited).
- Several named custom presets (e.g. `[custom_preset.survey]`).
- Radio link maths on the computer (OpenCL) if the page is slow on field notebooks.

---

## Docs to update

- `config_layout.py` notes for `inside_city`, `ray_device`, `gpu_name`, `gpu_precision`,
  `line_of_sight`, `adaptive_rays`, `adaptive_vertical_m`, `adaptive_max_gap_m`,
  `adaptive_alt_margin_m`, `[custom_preset]` (and `[city] order` if added); regenerate
  `config.ini.example`.
- `README.txt`: line-of-sight section (local ground, 5 m rule, adaptive rays in plain
  words, ground is 30 m data, levels by route length, Custom, work limit, devices,
  switching it off, Calculate now, "lost below" approximate under the margin), precision
  section (dynamic timer), offline section, Building data section, OpenCL setup per vendor,
  `--no-los`, `run_extreme.sh`, `run_custom.sh`.
- `manuals/BUILDING_DATA.md`: several datasets, priorities, overlaps, the packed data stored at import.
- `manuals/EARTH_ENGINE.md`: when Earth Engine is still used; chunks.
- New `manuals/GRAPHICS_CARD.md`: OpenCL on NVIDIA / AMD / Intel and on the processor (PoCL),
  single vs double, Extreme and Custom, typical times, troubleshooting.
- `README.md` (GitHub): features list.
- `packaging/release-notes-linux.md`, `release-notes-windows.md`: 0.5 entry.
- `packaging/windows/uavmap.spec`: PyOpenCL, its ICD loader DLL and the `.cl` kernel file.
- `CLAUDE.md`: ray engine, kernel, packed data at import, merge, settings, 5 m rule,
  adaptive rays, presets by route length, rays by distance, result format, Custom,
  `timing.json`, line-of-sight switch.

## Checks before release

Already done in the sandbox (repeat on the real code):
- Array maths and OpenCL (double) vs shapely: identical on 5,000 rays / 2.77 million hits,
  including L-shaped buildings, very short rays, rays along streets.
- Adaptive rays vs a ray every 5 m: worst 0.4 dB optimistic at the planned altitude, 0.2 dB
  at 80-100 m below it (synthetic city; see [ADAPTIVE_RAYS.md](ADAPTIVE_RAYS.md)).

Still to do:
- Same comparisons on **real Tejido Urbano data** and on a real **NVIDIA and AMD card**,
  Linux and Windows; one integrated GPU if available.
- Timing on 0.45 and 0.5, same big city mission with real Earth Engine: `shapely`, `cpu`,
  OpenCL processor, graphics card, for each preset, adaptive on and off.
- **5 m rule**: routes of 4, 9, 14, 24 km and 1% over each cap: largest gap between rays and
  largest bin <= 5 m on the covering preset; over the cap, spacing grows smoothly (no 2x jump).
- **Adaptive rays**: worst optimistic error under 1 dB on real data for low, medium and
  high flights, straight away, sideways, circles, close to tall towers; changing altitude
  or home re-checks; lines below the margin shown as approximate.
- **Result size**: `/api/los` reply and saved file for Mid 10 km and Extreme 25 km; page
  stays responsive; radio maths time in the browser on a field notebook.
- **Custom**: values change the check without restart; clamping, defaults, warnings; work
  limit message; label; "below 5 m"; workers use the same values; cache; saved missions.
- **Timer**: estimate after the first check within ~30% on the second; smooth countdown;
  all stages shown; 2x warning; `timing.json` survives restarts and a bad entry.
- **Line of sight off**: no `/api/los`; "off" / "not calculated" everywhere, never "clear";
  Calculate now; waypoint edits; saved missions; `--no-los`.
- `inside_city = local` vs `earthengine` on 5-10 saved city missions.
- Two overlapping datasets; mission crossing the city edge; no internet; no city data.
- No OpenCL / device without double: clear fallback message.
- PyOpenCL inside the Windows build (`--selftest` shows the device).
- Usual checks from CLAUDE.md.

## Open questions

- Is the Open Buildings pack (item 7) in 0.5 or later?
- Which second dataset first (Overture, OpenStreetMap, another)?
- Which graphics cards are available for testing (model, Linux or Windows)?
- Strip half width: 15 m on every fixed preset (0.45 had 10 / 12 / 15)? OK?
- Custom defaults: same as Mid (10 km, 5 m)? Work limit 50 million steps OK?
- Adaptive rays on by default? Margin 50 m below the planned altitude OK?
- Run a big HIGH mission on 0.45 and note the `Line of sight times` line: it tells how much
  of the wait is Earth Engine.
