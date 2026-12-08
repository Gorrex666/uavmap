# Line of sight on a graphics card (optional)

Since 0.5 the line of sight works out all rays at once. It can run on:

| Device | What you need | Speed |
|---|---|---|
| Graphics card: NVIDIA, AMD or Intel | Its normal driver (it brings OpenCL) and PyOpenCL | fastest on big checks (long routes, Custom) |
| OpenCL on the processor | PoCL (Linux: `pip install pyopencl[pocl]`) or Intel's CPU runtime | very fast; no graphics card needed |
| Plain processor maths (numpy) | nothing | fine for everyday checks; uses every processor core (`config.ini [performance] threads`) |

Without a graphics card everything works: the app uses the next one in the list. All three
give the same buildings as the method of 0.45 (tested on 5,000 rays and 2.7 million buildings
hit).

## Set up

- **Windows installer:** PyOpenCL is included. Install the latest driver from NVIDIA, AMD or
  Intel. That's all.
- **Linux:** the installer tries `pip install pyopencl`. The driver must provide OpenCL:
  - NVIDIA: the proprietary driver (`nvidia-opencl-icd` on Debian/Ubuntu, usually installed with it).
  - AMD: `mesa-opencl-icd` (Rusticl) or AMD's ROCm OpenCL (`rocm-opencl-runtime`).
  - Intel: `intel-opencl-icd`.
  - Also `ocl-icd-libopencl1`. Check with `clinfo -l`: your card must be listed.
  - No card: `~/uavmap/.venv/bin/pip install "pyopencl[pocl]"` gives OpenCL on the processor.

At start the terminal prints which one is used, for example:

```
Rays: AMD Radeon RX 7800 XT (graphics card, OpenCL, double)
Rays: pthread-Intel(R) Core(TM) i5 (processor, OpenCL, double)
Rays: processor (numpy) - PyOpenCL is not installed; using the processor (numpy)
```

## Settings (`config.ini [performance]`)

- `ray_device = auto`: a graphics card if one works, else OpenCL on the processor, else numpy.
  `gpu` = the graphics card only. `cpu` = numpy only. `shapely` = the 0.45 method (slow; for
  comparison).
- `gpu_name =`: with several OpenCL devices, part of the name of the one to use (`RTX`, `Radeon`).
- `gpu_precision = double`: 64-bit numbers, the same results as the processor. `single` is
  faster on gaming cards but can differ by a few metres for a wall running almost along the
  edge of the checked strip (tested: 5 of 2.7 million building hits). Cards without 64-bit
  numbers use single; the terminal says so.

## Which precision on which computer

The line under **Calculation precision** shows the time a check should take on this
computer, learned from your last checks. As a guide (synthetic dense city, 2-core cloud
machine, no graphics card, buildings part only):

| Route, 5 m | Rays | Time |
|---|---|---|
| Mid, 10 km | about 2,000 (fewer with adaptive rays on high flights) | about 2-4 s |
| High, 15 km | about 3,000 | about 7 s |
| Extreme, 25 km | about 5,000 | tens of seconds; a graphics card helps |

What takes the time after the ray maths: finding the buildings near each ray, and (outside the
city data) Earth Engine. Very long rays (home far from the route) take longer.

## Troubleshooting

- **"no OpenCL device found"**: the driver has no OpenCL, or PyOpenCL is missing. Check
  `clinfo -l` (Linux). The app keeps working on the processor.
- **The wrong card is used**: set `gpu_name` to part of the right one's name.
- **"OpenCL failed, using the processor"** in the terminal: a driver problem during a check.
  That check is redone on the processor, so the result is still right. Update the driver, or
  set `ray_device = cpu`.
