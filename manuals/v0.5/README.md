# uavmap 0.5 plan: run locally as much as possible

Built in uavmap 0.5 (`rays.py`, `analysis.py`, `los_settings.py`, `build_city.py`). This folder
keeps the plan and the tests behind it. Not built: the Open Buildings pack for the city (plan
item 7), and the per-area download outside the city (option A); both are for later.

The prototypes were written against 0.45: `fixed5.py` patches 0.45's `analysis.py` and does
not run on 0.5, so `pipeline.py` / `adaptive.py` need a 0.45 checkout
(`git checkout v0.45-linux -- analysis.py` in a copy). `engine.py`, `batch.py`, `compare*.py`
and `make_city.py` still run.

- [PLAN.md](PLAN.md): the 0.5 plan, with the review and test results.
- [ADAPTIVE_RAYS.md](ADAPTIVE_RAYS.md): adaptive ray spacing (maths and tests).
- [prototypes/](prototypes/): throwaway scripts used for the tests.

## Prototypes

| File | What it does |
|---|---|
| `make_city.py` | Makes a synthetic Buenos-Aires-like city (115 m blocks, lots along the edges, some L shapes) as GeoJSON lines. |
| `engine.py` | City ray profiles with plain array maths, one ray at a time (numpy). |
| `batch.py` | The same maths for all rays at once: numpy version and the OpenCL kernel (single / double). |
| `compare.py` | `engine.py` against `City.ray_profile()` (shapely): results and speed. |
| `compare_batch.py` | `batch.py` (OpenCL single, double, numpy) against shapely. |
| `pipeline.py` | Times the real 0.45 line-of-sight pipeline (fake Earth Engine bins) for routes of several lengths. |
| `fixed5.py` | Patches `analysis` in memory to the planned 5 m presets (fixed bins). |
| `adaptive.py` | Adaptive ray spacing against a ray every 5 m (radio link loss, as `linkProf()` in `app.js`). |
| `adaptive_low.py` | Same, tested below the planned altitude (the page's "lost below" line). |

None of them change the app or the repository. They write city data only where
`UAVMAP_DATA` points: always set it to an empty folder outside the repository.

### Run them

```sh
python3 -m venv /tmp/v05 && /tmp/v05/bin/pip install numpy shapely pyshp pillow "pyopencl[pocl]"
D=$(mktemp -d)                                    # test data, outside the repository
/tmp/v05/bin/python docs/v0.5/prototypes/make_city.py $D/city.geojsonl 3000   # 3 x 3 km
UAVMAP_DATA=$D /tmp/v05/bin/python build_city.py $D/city.geojsonl
UAVMAP_DATA=$D /tmp/v05/bin/python docs/v0.5/prototypes/compare.py 300
UAVMAP_DATA=$D /tmp/v05/bin/python docs/v0.5/prototypes/compare_batch.py 1000
UAVMAP_DATA=$D /tmp/v05/bin/python docs/v0.5/prototypes/pipeline.py LOW,MID,HIGH 2
```

`pipeline.py` with longer routes and `adaptive.py` need the 10 x 10 km city
(`make_city.py ... 10000`, about 270,000 buildings, 35 MB). `adaptive.py` takes a few
minutes on 2 cores.

`pyopencl[pocl]` gives OpenCL on the processor (Linux), so the kernel runs without a
graphics card. With a graphics card and its driver, PyOpenCL uses the card.
