# Building data

uavmap checks your route against **local building data** where you have it (exact, works
offline) and against **Google Open Buildings 2.5D** everywhere else. Everything below is in
the page, in the **Building data** section of the left panel.

> **Planning aid only.** Every dataset misses things (new buildings, masts, antennas, cranes,
> wires, trees) and some heights are estimates. Always check the route yourself.

## Buenos Aires

The installer offers to download the city's Tejido Urbano data (BA Data, CC BY 2.5 AR).
If that fails, download [tejido.zip](https://cdn.buenosaires.gob.ar/datosabiertos/datasets/secretaria-de-desarrollo-urbano/tejido-urbano/tejido.zip) yourself and use **Import file…** (below): the app picks
the `altura` field by itself. Or in a terminal: `.venv/bin/python lib/build_city.py --download-ba`.

## Another city or source

1. Get a building file for your area (see the list below): a **.zip** with a shapefile or
   GeoJSON inside (a .zip inside the .zip is fine), a **.geojson**, or GeoJSON lines
   (**.geojsonl**, .ndjson). In GPS coordinates: WGS84, or a datum that matches it, like
   SIRGAS / POSGAR 2007 / ETRS89 / NAD83.
2. Click **Import file…** and pick it. The app looks inside and shows what it found, with
   its choice already selected:
   - **Height**: the field with the height in metres above the ground (`altura`,
     `height` …). Text like `"21 m"` or `"12,5"` is read.
   - **Floors**: used where a building has no height: floors × **m/floor** (3 m). Choose
     both for Overture (`height`, `num_floors`) or OpenStreetMap (`height`, `building:levels`).
   - **Name**: what the map credits show. Put the source and licence here.
3. Click **Import**.

The app leaves out buildings with no height and tells you how many. The new data replaces
the one you had; map tiles, ground heights and analysed missions update by themselves, no
restart.

**Remove** goes back to Open Buildings everywhere.

**Map shows** (Map and graph section) picks what the map draws where both have buildings (saved in
`config.ini`). It only changes the map: the route check uses **Buildings** (Route check section).

**Missing heights:** where your data covers the map, Open Buildings is not used for the route
check, so a building left out for having no height is not checked at all. The app warns when
more than 1 in 5 buildings had no height. Then use another source, or choose **Buildings** >
*Highest of both* and set `inside_city = earthengine` in `config.ini [earthengine]`. With the
normal `local`, Open Buildings is not asked inside your data, so *highest of both* alone changes
nothing there.

## Several datasets (since 0.5)

In the import form, **Use** chooses *instead of the data you have* (as before) or *added below
the data you have*. The section then lists the datasets, highest first:

- Each is kept on its own in `city_sources/` (data folder), and they are **merged** into the
  data the app uses (`city_buildings.sqlite`).
- In each coverage square (about 230 x 280 m), the **highest dataset that covers it wins**:
  where it covers the square and the 8 around it, lower datasets are not used there.
- At the **edge** of a higher dataset, a lower dataset's building is kept only if it does not
  overlap any building of the higher ones: it fills gaps, never doubles a building.
- **↑ ↓** change the order, **✕** removes one; the rest are merged again (seconds for a city
  district, a minute or two for a whole city). **Remove** removes them all.
- The map credits show every dataset in use (*A + B*).
- Terminal: `lib/build_city.py FILE --add` adds a file below the others, `lib/build_city.py --list` lists them.
- The data you had before the last change is kept as `city_buildings.sqlite.bak` (data folder).
  The page has no button for it: to go back, import your file again.

## Downloaded areas (since 0.56)

Outside your own building data the app asks Earth Engine for Open Buildings and ground heights,
one request per batch of rays: on long flights that is most of the wait. A **downloaded area**
keeps both images for a box on this computer (data folder, `areas/`), and checks inside it are
worked out locally, from the same images, in seconds, and also offline.

- **This mission's area**: home and the route, 500 m more on every side. **Draw a box**: drag
  on the map (Esc cancels). The box, its size and the download size show first; **Download**
  confirms. Up to 5,000 km² per area (70 x 70 km; until 0.591: 1,000).
- **A stopped download goes on** (since 0.592): what came is kept, the list shows the area with its
  percentage, and **▶** gets the rest. It is used for checks when it is complete.
- Disk: about 130 MB per 1,000 km², plus the outlines. Hardly any memory: the app reads only the
  places it needs. Why not larger: 32-bit Windows gives a program 2 GB of addresses. Measured there
  with the app loaded: 1,620 MB free in one piece; an area of 5,000 km² takes 655 MB, and a route from
  one area into another needs two at a time.
- A ray or a piece of the route is worked out here only when one area holds all of it. So one large
  area is better than several small ones next to each other.
- Open Buildings every 4 m (Earth Engine reads it at 2 m and keeps the highest value of each
  4 m pixel, so a downloaded area is never lower than Earth Engine), ground heights every 25 m.
- Rays and route samples inside an area skip Earth Engine; the rest still use it. The time
  estimate under **Line of sight** (Route check section) counts them.
- Areas downloaded with one ground model (FABDEM or Copernicus) are not used with the other.
- **Downloaded areas on the map** (switch under *Map shows*, `config.ini [map] show_areas`) draws
  them as dashed boxes with their names: hover a name for its details, click it to zoom.
- To check an area against Earth Engine: `python3 lib/areas.py compare MISSION_FILE` (the largest
  differences on some rays); `python3 lib/areas.py list` lists them.

### Building outlines (since 0.585)

The Open Buildings heights are 4 m squares: a roof is a blurred patch that runs over the street.
Google's other dataset (Open Buildings v3, drawn from 50 cm pictures) has the **outline** of each
building but no heights. The app puts the two together: each outline in a downloaded area gets one
roof height, from the squares inside it.

- They come with every new area. For an area you already have, press **+ outlines** in its row.
- On the map at every zoom, on top of the squares, also offline. Switch them off with the layers
  button (*Building outlines*) to compare. Where a building has no outline you still see the squares.
- The height at the mouse is the roof of the outline under it.
- **Map only.** The route check and the line of sight read the squares, as before.
- Coverage: Africa, Latin America, the Caribbean, South and Southeast Asia. Elsewhere the app says
  that there are none, and the area works as before.
- About 140 bytes per building on disk.

**Where they come from (since 0.591).** The app takes the way that will be done first:

- **Google's files**, for large areas. One file per S2 cell of level 6 (about 140 km wide), the ones Google's own
  download notebook uses: `storage.googleapis.com/open-buildings-data/v3/polygons_s2_level_6_gzip_no_header/`. Greater
  Buenos Aires is `95bd`, 650 MB. No account and no Earth Engine. The app reads the file while it comes in and keeps the
  buildings of your area. The file stays 7 days in `areas/google/`, for the next area nearby.
- **Earth Engine**, for small areas: one request per 1.2 km square, more where houses are dense, 16 at a time. Also when
  the files cannot be reached, or your connection is slow.

It is the same data set, so the same outlines and heights come out.

### Copy areas to another computer

`python3 lib/share_areas.py export` writes your downloaded areas, with their outlines, into one file in Downloads.
`python3 lib/share_areas.py import FILE` adds them on the other computer. Linux and Windows, in any direction. Windows: Start
menu > *uavmap - Share areas*, or drop the file on the uavmap icon. All options: `python3 lib/share_areas.py --help`.

**How good is it?** Measured in December 2026 against the Buenos Aires city data (Tejido Urbano),
120 pieces of 1 km². The outlines in this table are the city's own shapes: the best case. Google's real
ones are below. Metres above sea level, roofs only:

| | average | off by | more than 5 m too low |
|---|---|---|---|
| Squares, all roofs | +8.7 | 9.3 | 2.0 % |
| Outlines, all roofs | +10.0 | 10.2 | 0.7 % |
| Squares, roofs of 20 m and more | +10.1 | 13.9 | 12.5 % |
| Outlines, roofs of 20 m and more | +13.8 | 15.3 | 5.0 % |


Google's real outlines (2.25 million in an area of 959 km², 80 pieces of 1 km² inside the city):

| | average | off by | more than 5 m too low |
|---|---|---|---|
| Squares, where there is an outline | +8.8 | 9.1 | 1.2 % |
| Outlines there | +9.4 | 9.8 | 1.0 % |
| Squares, 20 m and more, where there is an outline | +11.2 | 14.0 | 9.5 % |
| Outlines there | +11.0 | 13.9 | 9.3 % |

- **Only 64 %** of the roof area has an outline, and 48 % of the roofs of 20 m and more. 20 % of the
  outlines' area has no roof of the city data under it.
- **They lie a few metres off.** Best fit against the city data in 115 squares of 400 m: 2.5 m to the north
  in most of the city, 1 to 3.5 m to the east in the centre and the east (another satellite picture). The
  4 m squares are off too: about 4 m to the north and 1.5 m to the west. So one cannot correct the other,
  and the app draws both where Google put them.
- Outlines make the **shapes** right. They do not make the heights better: those are still Google's
  estimate, most of them too high, some tall buildings too low.
- One reason they are too high: the app adds the building's height to the Copernicus surface model, and
  over a dense city that surface already holds part of the buildings. On the bare ground instead, the
  highest thing within 20 m comes out 5 m too high on average, not 10; but then about 4 % of the
  places are more than 5 m too low, not 1 %. The app keeps the safer one.
- Why the checks do not use outlines: they look for the highest thing within 20 m, and there the
  shapes changed almost nothing (more than 5 m too low: 0.8 % of the places with the squares, 0.6 %
  with perfect outlines). And where Google misses a building, cutting the squares at the outlines
  would take a real obstacle away.

Compare your own area with your city data: `python3 test/outlines_vs_city.py`.

## Where to get building data

| Source | Coverage | Heights | Licence | Get it |
|---|---|---|---|---|
| Tejido Urbano (GCBA) | City of Buenos Aires | Every building | CC BY 2.5 AR | [tejido.zip](https://cdn.buenosaires.gob.ar/datosabiertos/datasets/secretaria-de-desarrollo-urbano/tejido-urbano/tejido.zip), then **Import file…** |
| Overture Maps buildings | World | `height` and `num_floors` where known; often missing outside big cities | ODbL | `pip install overturemaps`, then `overturemaps download --bbox=WEST,SOUTH,EAST,NORTH -f geojson --type=building -o buildings.geojson` |
| OpenStreetMap | World | `height` (includes the roof) or `building:levels` where mappers added them | ODbL | [overpass-turbo.eu](https://overpass-turbo.eu/): query `building` in your area, Export → GeoJSON. Or use Overture, which includes OSM |
| GlobalBuildingAtlas (TU Munich, 2025) | World | Estimated from satellite images for almost every building (errors of a few metres) | Heights: CC BY-NC 4.0, **non-commercial** | [github.com/zhu-xlab/GlobalBuildingAtlas](https://github.com/zhu-xlab/GlobalBuildingAtlas) |
| Microsoft Global ML Building Footprints | Most of the world | Estimated for part of the buildings | ODbL | [github.com/microsoft/GlobalMLBuildingFootprints](https://github.com/microsoft/GlobalMLBuildingFootprints) |
| EUBUCCO | EU + Switzerland | About three quarters of buildings | Mostly ODbL | [eubucco.com](https://eubucco.com/) |
| City / national open data | Varies | Look for a height or floors field | Varies | Argentina: [datos.gob.ar](https://datos.gob.ar/acerca/seccion/datos-geoespaciales), [Córdoba](https://gobiernoabierto.cordoba.gob.ar/data/datos-abiertos), [Rosario](https://datos.rosario.gob.ar/), [Mendoza](https://datos.ciudaddemendoza.gob.ar/) |

Find your area's box (west, south, east, north) with [bboxfinder.com](http://bboxfinder.com/).
Keep it to the area you fly in: a city or metro area, not a whole country.

The data stays on your PC and is never uploaded to GitHub. Respect each licence:
non-commercial data (GlobalBuildingAtlas heights, FABDEM ground) must not be used for paid work.

## A file the app does not take

- **Other coordinates** (UTM, Gauss-Krüger, …) or **another format** (GeoPackage, KML, …):
  open it in [QGIS](https://qgis.org/), right-click the layer → Export → Save Features As →
  Format *GeoJSON*, CRS *EPSG:4326* → then import that file.
- **Several sources together**: import them one by one with **Use: added below the data you
  have** (see above). Or merge them in QGIS (Vector → Data Management Tools → Merge Vector
  Layers), export as above, and import the result.
- **Height in another field**: rename the field to `height` in QGIS (or in the file).

## From a terminal (optional)

```sh
.venv/bin/python lib/build_city.py --download-ba          # Buenos Aires
.venv/bin/python lib/build_city.py buildings.zip          # any file above; --source "name (licence)"
.venv/bin/python lib/build_city.py more.geojson --add     # added below the data you have
.venv/bin/python lib/build_city.py --list                 # the datasets, highest first
```

Restart the app afterwards (the page buttons don't need a restart). On Windows, drop the
file on the uavmap icon.
