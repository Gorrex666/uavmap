# Line of sight on a graphics card (optional)

**You do not need one.** Since 0.580 the app has its own fast library for the processor
(`native/fast.c`). It is about 20 times faster than 0.579 without a graphics card, and it is
used by itself. The line of sight can run on:

| Device | What you need | Speed |
|---|---|---|
| Processor, fast library | nothing: it is in the Linux download and in both Windows installers | fastest; uses every processor core (`config.ini [performance] threads`) |
| Graphics card: NVIDIA, AMD or Intel | Its normal driver (it brings OpenCL) and PyOpenCL; `ray_device = gpu` | only part of the work runs on the card |
| OpenCL on the processor | PoCL (Linux: `pip install pyopencl[pocl]`) or Intel's CPU runtime | for comparison |
| Plain processor maths (numpy) | nothing | used where the fast library does not run |

All of them give the same buildings. The tests compare the fast library with numpy and with
the method of 0.45, height by height.

The fast library is ready for 64-bit PCs with Linux and for Windows (64-bit and 32-bit). On
another computer (a Raspberry Pi, for example) `1install.sh` compiles it if a C compiler is
installed, or do it by hand: `.venv/bin/python fast.py build`. `.venv/bin/python fast.py` says
whether it is used.

## Set up a graphics card

Set `ray_device = gpu` in `config.ini [performance]`. Then:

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
Rays: processor (fast library)
Rays: AMD Radeon RX 7800 XT (graphics card, OpenCL, double)
Rays: processor (numpy) - PyOpenCL is not installed; using the processor (numpy)
```

## Settings (`config.ini [performance]`)

- `ray_device = auto`: the fast library; without it a graphics card if one works, else numpy.
  `gpu` = the graphics card. `cpu` = the processor, no OpenCL. `shapely` = the 0.45 method
  (slow; for comparison).
- `gpu_name =`: with several OpenCL devices, part of the name of the one to use (`RTX`, `Radeon`).
- `gpu_precision = double`: 64-bit numbers, the same results as the processor. `single` is
  faster on gaming cards but can differ by a few metres for a wall running almost along the
  edge of the checked strip (tested: 5 of 2.7 million building hits). Cards without 64-bit
  numbers use single; the terminal says so.

## How long a check takes

The line under **Calculation precision** shows the time a check should take on this
computer, learned from your last checks. As a guide (made-up dense city, 2-core cloud machine,
whole route inside the city data, from opening the file to the radio result on the map):

| Route | Rays | 0.579 | 0.580 |
|---|---|---|---|
| 7 km | 3,500 | 3.5 s | 0.5 s |
| 16 km | 8,200 | 11.7 s | 1.2 s |
| 36 km | 17,300 | 39 s | 2.8 s |

Outside the city data the time is Earth Engine's: that did not change. Download the area once
(Building data > Downloaded areas) and it is as fast as inside the city. Very long rays (home
far from the route) take longer.

## Troubleshooting

- **"no OpenCL device found"**: the driver has no OpenCL, or PyOpenCL is missing. Check
  `clinfo -l` (Linux). The app keeps working on the processor.
- **The wrong card is used**: set `gpu_name` to part of the right one's name.
- **"OpenCL failed, using the processor"** in the terminal: a driver problem during a check.
  That check is redone on the processor, so the result is still right. Update the driver, or
  set `ray_device = cpu`.
