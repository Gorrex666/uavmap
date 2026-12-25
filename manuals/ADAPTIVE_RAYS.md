# Adaptive rays

Technical. You do not need this to use uavmap: **Precision: Automatic** does it for you.

For the line of sight uavmap draws a line ("ray") from home to every 2 m of the route, and looks for buildings every 5 m
along it. **Adaptive rays** leave out the rays that cannot show anything new. Same precision, less work.

This needs the roof heights, so it works only inside the city data. Elsewhere every ray stays.

## Idea

Seen from home, an aircraft that flies high and far away barely moves, and only the first part of the ray is low enough
for buildings to reach it. An aircraft that flies low and close sweeps across the city fast, and buildings can reach the
whole ray.

So the rays are close together where the view from home changes fast and buildings can get in the way, and further apart
where neither happens.

## The maths

Home antenna at height A (m above sea level), aircraft at distance D and height B. Height of the ray at distance r from home:

    z(r) = A + (B - A) * r / D

**Danger reach.** A building matters only where its roof, plus the first Fresnel zone of the radio, plus a margin, reaches
the ray:

    roof(r) + F(r) + margin >= z(r),    F(r) = sqrt(lambda * r * (D - r) / D)

- `roof(r)`: tallest roof in a 50 m grid cell along the ray, widened by the 15 m checked to each side.
- `lambda`: the longest wavelength of the radios in the menu (915 MHz: 0.33 m), so the zone is the widest one.
- `r_d`: the farthest r where this is true, the **danger reach**. Beyond it no building in the data touches the ray.

**Rules.** For two neighbouring rays, `r*` is the larger danger reach, `dtheta` the change of bearing and `ds` the change
of slope. The next ray is placed where one of these would be broken:

| Rule | Limit | Why |
|---|---|---|
| `r* * dtheta` | 2 m | Sideways precision where buildings can matter |
| `r* * abs(ds)` | 1 m | Height of the ray where buildings can matter |
| `max(D1, D2) * dtheta` | 25 m | The strips of neighbouring rays overlap: nothing falls between them |
| Route step, when buildings can reach the aircraft itself (`r_d >= D - 30 m`) | 2 m | Low flight among buildings changes with every metre |
| Route distance between rays | 100 m | Upper limit |
| A ray at every waypoint | | |

The 2 m are those of Automatic. In Custom they are `ray_step_m`.

**Example.** Roofs up to 60 m, aircraft 500 m up and 3 km away: the danger reach is about 480 m. Flying straight away from
home, a ray every 40 m or so is enough. Crossing sideways, one every 12 m or so. At 40 m height and 300 m away the danger
reach is the whole ray: no ray is left out.

## The "link lost" and "full signal" lines

The graph's two grey lines test lower altitudes with the same rays. So the rays are chosen for an aircraft 50 m lower than
planned (`adaptive_alt_margin_m`). The lines are exact down to there, and approximate below. The details of the check say so.

## Test

A made-up city of 10 x 10 km with 268,340 buildings, one lot in five 40 to 120 m tall: harsher than most of Buenos Aires.
Measured with a 5 m limit instead of 2 m, against a ray every 5 m, at 2.4 GHz and 915 MHz. "Too good" = the link looks
better than it is.

| Route | Altitude | Rays kept | Worst "too good" |
|---|---|---|---|
| Back and forth, 0.7 to 4 km from home | 40 m | 100 % | 0.0 dB |
| | 120 m | 76 % | 0.0 dB |
| | 300 m | 35 % | 0.1 dB |
| | 500 m | 31 % | 0.4 dB |
| Straight away from home, 0.1 to 6 km | 40 m | 100 % | 0.0 dB |
| | 120 m | 67 % | 0.0 dB |
| | 300 m | 38 % | 0.0 dB |
| | 500 m | 38 % | 0.0 dB |
| Circle, 300 m around home | 40 and 120 m | 100 % | 0.0 dB |
| | 300 m | 50 % | 0.2 dB |
| | 500 m | 32 % | 0.3 dB |
| Crossing, 3 km out | 40 and 120 m | 99 % | 0.0 dB |
| | 300 m | 45 % | 0.0 dB |
| | 500 m | 24 % | 0.0 dB |

## Settings

In `config.ini [performance]`. Custom has its own, in `[custom_preset]`.

| Setting | Default | What it is |
|---|---|---|
| `adaptive_rays` | yes | no = a ray at every step of the route |
| `adaptive_vertical_m` | 1 | Largest change of the ray's height between two rays (0.5 to 5) |
| `adaptive_max_gap_m` | 100 | Most metres of route between two rays (10 to 500) |
| `adaptive_alt_margin_m` | 50 | The rays are right down to this many metres below the plan (0 to 200) |

In the code: `make_rays()`, `roof_grid()` and `danger_reach()` in `lib/analysis.py`, `uf_reach` and `uf_select` in
`native/fast.c`.
