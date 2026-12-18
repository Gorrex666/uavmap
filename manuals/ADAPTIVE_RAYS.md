# uavmap 0.5: adaptive ray spacing (plan item 4b, tested)

How uavmap places its rays (technical). The 0.5 plan and prototypes it came from were removed in 0.599
(they are in the git history, docs/v0.5). Built in 0.5: `make_rays()`, `roof_grid()` and
`danger_reach()` in `analysis.py`; tested again there (same results).

## Idea

Seen from home, an aircraft flying high and far away barely moves: its bearing and its
elevation angle change slowly, and the part of each ray that buildings can reach is short
(near home). An aircraft flying low and close sweeps across the city fast, and buildings
can reach the whole ray. So rays should be dense where the view from home changes fast and
buildings can get in the way, and sparse where neither happens.

## The maths

Home antenna at height A (m above sea level), aircraft at horizontal distance D and height
B. The ray's height at distance r from home:

    z(r) = A + (B - A) * r / D

**Danger reach.** A building can only matter where its roof, plus the radio's first
Fresnel zone, plus a margin, reaches the ray:

    roof(r) + F(r) + margin >= z(r),    F(r) = sqrt(lambda * r * (D - r) / D)

`roof(r)` = tallest roof (m above sea level) in a 50 m grid cell along the ray, widened by
the strip half width (from the building boxes; cheap). `lambda` = the longest wavelength of
the app's radios (915 MHz: 0.33 m), so the zone is the widest one. `r_d` = the farthest r
where this holds: the **danger reach** of that ray. Past `r_d` no building in the data can
touch the ray or its Fresnel zone.

**Gap between two neighbouring rays** (positions 1 and 2 on the route), inside the danger
reach `r* = max(r_d1, r_d2)`:

- sideways: the bearing change `dtheta` opens a wedge of width `r * dtheta`; at most
  `r* * dtheta`.
- up / down: the ray slope `s = (B - A) / D` changes by `ds`; the ray height at r moves by
  `r * ds`; at most `r* * |ds|`.

**Rules.** The next ray is placed where any of these would be broken:

| Rule | Limit | Why |
|---|---|---|
| `r* * dtheta <= G_lat` | 5 m (the preset's step) | sideways precision where buildings can matter |
| `r* * abs(ds) <= G_vert` | 1 m | height of the ray where buildings can matter |
| `max(D1, D2) * dtheta <= 2 * W - 5` | 25 m (W = 15 m strip) | the strips of neighbouring rays always overlap: nothing falls between them |
| aircraft end inside the danger reach (`r_d >= D - 30 m`) → route step <= `G_lat` | 5 m | low flight among buildings: what is near the aircraft changes with every metre |
| route distance between rays <= `S_max` | 100 m | upper limit |
| a ray at every waypoint | | as today |

**Example.** Home antenna 2 m, roofs up to 60 m, aircraft 500 m up, 3 km away: `r_d` is
about 350 m. Flying straight away, the bearing does not change and the slope changes so
slowly that the 1 m vertical rule allows a ray every ~100 m (S_max) instead of every 5 m:
about 20x fewer rays. Crossing sideways at 3 km: the sideways rule allows a ray every
~43 m, and the strip-overlap rule every ~25 m: about 5x fewer. The same aircraft at 40 m,
300 m away among 60 m buildings: the danger reach covers the whole ray, so rays stay
every 5 m.

## Test (sandbox, synthetic 10 x 10 km city, 268,340 buildings, roofs up to 120 m)

Truth = a ray at every 5 m route sample. Adaptive rays are a subset of those, so every
truth ray can be compared. Each route sample takes the worse of its two neighbouring
adaptive rays (the page's rule). Measured: radio diffraction loss (Deygout, the same
maths as `linkProf()` in `app.js`), 2.4 GHz and 915 MHz. "Optimistic" = adaptive says the
link is better than the truth.

| Route | Altitude | Rays (5 m → adaptive) | Worst optimistic error |
|---|---|---|---|
| Lawnmower 9.9 km, 0.7-4 km from home | 40 m | 2395 → 2395 (100%) | 0.0 dB |
| | 120 m | 2395 → 1827 (76%) | 0.0 dB |
| | 300 m | 2395 → 829 (35%) | 0.1 dB |
| | 500 m | 2395 → 742 (31%) | 0.4 dB |
| Straight away from home, 0.1-6 km | 40 m | 1201 → 1201 (100%) | 0.0 dB |
| | 120 m | 1201 → 809 (67%) | 0.0 dB |
| | 300 m | 1201 → 451 (38%) | 0.0 dB |
| | 500 m | 1201 → 454 (38%) | 0.0 dB |
| Circle 300 m around home | 40 / 120 m | 385 → 385 (100%) | 0.0 dB |
| | 300 m | 385 → 193 (50%) | 0.2 dB |
| | 500 m | 385 → 125 (32%) | 0.3 dB |
| Crossing 3 km out | 40 / 120 m | 1401 → 1393 (99%) | 0.0 dB |
| | 300 m | 1401 → 627 (45%) | 0.0 dB |
| | 500 m | 1401 → 339 (24%) | 0.0 dB |

No sample was more than 1 dB optimistic in any case above. The same numbers came out when
re-run from the prototypes (git history, docs/v0.5/prototypes/).

The synthetic city is harsh: one lot in five is 40-120 m tall, everywhere. Real Buenos
Aires has lower roofs in most areas, so the danger reach is shorter and the savings at
100-150 m should be larger. Test again on Tejido Urbano.

**What the first version got wrong (fixed above):** without the "aircraft end inside the
danger reach" rule, a low flight straight away from home (40 m) dropped to 15% of the rays
and was up to 6.4 dB too optimistic (5% of samples over 3 dB): buildings next to the
aircraft change with every metre even when the view from home does not.

## The page's "lost below" / "full signal from" lines

The page tests lower altitudes than planned with the same rays (`linkFloor()` searches from
the ground up). Rays chosen for the planned altitude were tested lower down
(prototype adaptive_low.py, in the git history):

| Planned | Rays chosen for | Tested at | Rays | Worst optimistic |
|---|---|---|---|---|
| 300 m | 300 m | 220 m | 35% | 0.0 dB |
| 500 m | 500 m | 400 m | 31% | 0.2 dB |
| 120 m | 120 m | 60 m | 76% | **3.5 dB** (0.1% of samples) |
| 120 m | 60 m | 60 m | 100% | 0.0 dB |

So: choose rays for `planned altitude - adaptive_alt_margin_m` (default 50 m), so the
lines stay right down to that height. Below it, the page draws the lines dashed/grey with
"approximate below N m". With a low plan, that margin brings back every ray, which is right.

## Where it goes in 0.5

- Replaces "rays every 5 m along the route" for the line of sight. The precision aim
  becomes: **5 m sideways and 1 m up/down wherever buildings can reach the ray**; the
  route check samples stay every 5 m.
- Presets: the caps count adaptive rays, so each preset covers longer high flights at the
  same precision. Low / Mid / High / Extreme keep their full-detail lengths for the worst
  case (low flight); the timer line shows the real count: "Mid: 1440 rays at 5 m → 410
  adaptive rays".
- Altitude per point comes from the mission (`p.plan`, metres above sea level), home
  height from the ground file + `HOME_AGL` (2 m), as the page does.
- Roof grid: built once per home from the building boxes (or stored at import with the
  grid index of item 3). Ground from the local ground file (item 1); outside the city,
  Open Buildings pack (item 7) or a fixed assumed roof height (setting) for rays that go to
  Earth Engine.
- Cheap: the choice is one pass along the route with a short grid walk per sample; it
  runs before any ray is cast. In the test it took well under a second.
- Changing the planned altitude or home changes the ray set, so the cache key must include
  the altitudes (the mission text already does) and home (already in the key).

### Settings (`config_layout.py`, section `[performance]`)

```
adaptive_rays = yes
adaptive_vertical_m = 1
adaptive_max_gap_m = 100
adaptive_alt_margin_m = 50
```

> adaptive_rays: yes = more rays where the view from home changes fast and buildings can
> reach the line (low, close, sideways flight), fewer where they cannot (high, far,
> straight away). Same precision, often 2-4x fewer rays on high flights. no = a ray every
> step along the whole route, as in Low / Mid / High.
>
> adaptive_vertical_m: largest change of the line's height between two rays, where
> buildings can reach it. 0.5-5.
>
> adaptive_max_gap_m: never more than this many metres of route between two rays. 10-500.
>
> adaptive_alt_margin_m: rays are chosen for this many metres below the planned
> altitude, so "lost below" and "full signal from" stay right down to there. 0-200.

Custom gets the same four keys in `[custom_preset]` (so it can differ from the fixed
presets); `ray_step_m` is the sideways limit `G_lat`.

### Checks before release

- Same comparison as above on Tejido Urbano: worst optimistic error under 1 dB at the
  planned altitude and down to the margin, for low, medium and high flights; routes
  straight away, sideways, circles, lawnmower, close to tall towers.
- Changing the planned altitude or home re-checks (no cached result reused).
- The page's lines below the margin are shown as approximate.
- Timer and caps count adaptive rays.
- `adaptive_rays = no` gives the plain 5 m result.
