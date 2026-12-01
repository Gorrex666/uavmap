# Using building data from other sources

uavmap checks your route against two kinds of building data:

- **Local building data** (`city_buildings.sqlite`): building outlines with heights,
  stored on your PC. Out of the box this is Buenos Aires "Tejido Urbano". It is exact
  and works offline.
- **Google Open Buildings 2.5D** (through Earth Engine): used wherever the local data
  has no buildings.

This guide shows how to make the local data from **any** source: another city, a
national dataset, OpenStreetMap, Overture Maps or a global dataset. You can also
merge several sources into one.

> **Planning aid only.** Every dataset misses things (new buildings, masts, antennas,
> cranes, wires, trees) and some heights are estimates. Always check the route yourself.

## How the app uses the local data

The app splits the map into cells of about 250 m:

| Cell | What the app uses |
|---|---|
| Has local data, and so do all 8 neighbours | Local data **only** |
| Has local data, but a neighbour does not (edge) | The higher of local data and Open Buildings |
| No local data | Open Buildings |

Only buildings **with a height** count. A building with no height is dropped, so in a
cell that has local data that building is **invisible** to the route check.
Use a source where (almost) every building has a height, or fill the gaps
(see step 3). If you are not sure about the data, choose **Buildings: highest of both**
in the page: it always uses the higher of local data and Open Buildings.

What the local data needs:

- Building outlines (polygons) in **WGS84** (GPS coordinates, EPSG:4326).
- A height for each building in **metres above the ground** (not above sea level), in a
  field called `altura`.
- One area at a time: a city or metro area. The app downloads ground heights for the
  whole area of the data, and that can fail for very large areas (a whole province or
  country).

## Where to get building data

| Source | Coverage | Heights | Licence | Get it |
|---|---|---|---|---|
| Tejido Urbano (GCBA) | City of Buenos Aires | Every building | CC BY 2.5 AR | [data.buenosaires.gob.ar](https://data.buenosaires.gob.ar/) |
| Overture Maps buildings | World | `height` (m) and `num_floors` where known; often missing outside big cities | ODbL | `overturemaps` tool (below) |
| OpenStreetMap | World | `height` (m, includes the roof) or `building:levels` where mappers added them | ODbL | [overpass-turbo.eu](https://overpass-turbo.eu/) (Export → GeoJSON), or use Overture, which includes OSM |
| GlobalBuildingAtlas (TU Munich, 2025) | World | Estimated from satellite images for almost every building (errors of a few metres) | Heights and LoD1 models: CC BY-NC 4.0, **non-commercial**; some outlines ODbL | [github.com/zhu-xlab/GlobalBuildingAtlas](https://github.com/zhu-xlab/GlobalBuildingAtlas) |
| Microsoft Global ML Building Footprints | Most of the world | Estimated for part of the buildings (`-1` = unknown) | ODbL | [github.com/microsoft/GlobalMLBuildingFootprints](https://github.com/microsoft/GlobalMLBuildingFootprints) |
| EUBUCCO | EU + Switzerland | About three quarters of buildings | Mostly ODbL (a few parts CC BY-SA / CC BY-NC) | [eubucco.com](https://eubucco.com/) |
| City / national open data | Varies | Look for a height or floors field | Varies | Argentina: [datos.gob.ar](https://datos.gob.ar/acerca/seccion/datos-geoespaciales), [Córdoba](https://gobiernoabierto.cordoba.gob.ar/data/datos-abiertos), [Rosario](https://datos.rosario.gob.ar/), [Mendoza](https://datos.ciudaddemendoza.gob.ar/) |

Tips:

- An official city dataset (like Tejido Urbano) is usually the best. Then
  GlobalBuildingAtlas (complete but estimated). OSM and Overture are good where local
  mappers added heights; check how many buildings have one before you rely on them.
- Respect each licence. The data stays on your PC and is never uploaded to GitHub
  (`.gitignore` excludes it), but non-commercial data (GlobalBuildingAtlas heights,
  FABDEM ground) must not be used for paid work.

## Step by step

All commands run in the uavmap folder. You need the GDAL tools once:

```sh
sudo apt install gdal-bin
```

### 1. Download the data for your area

Find your area's bounding box (west, south, east, north) with
[bboxfinder.com](http://bboxfinder.com/) or similar. Keep it to the area you fly in.

Example, Overture Maps (here: a box over Rosario):

```sh
.venv/bin/pip install overturemaps
.venv/bin/overturemaps download --bbox=-60.75,-33.02,-60.60,-32.88 \
    -f geojson --type=building -o overture.geojson
```

For other sources, download the files that cover your area from their pages.

### 2. Look at the data

```sh
ogrinfo -so -al overture.geojson
```

Write down three things from the output:

- **Layer name** (here `overture`)
- the **height field**, and maybe a **floors field** (here `height` and `num_floors`)
- the **coordinate system**: it does not matter, step 3 converts it

Open the file in QGIS if you want to see it on a map.

### 3. Convert it to a shapefile with an `altura` field

The general command (replace `LAYER`, `HEIGHT`, the file names):

```sh
ogr2ogr -f "ESRI Shapefile" -t_srs EPSG:4326 -dialect SQLite \
    -sql "SELECT geometry, HEIGHT AS altura FROM LAYER WHERE HEIGHT > 0" \
    buildings.shp input-file
```

Ready-made versions:

**Overture Maps** (height, else 3 m per floor):

```sh
ogr2ogr -f "ESRI Shapefile" -t_srs EPSG:4326 -dialect SQLite \
    -sql "SELECT geometry, COALESCE(height, num_floors * 3.0) AS altura
          FROM overture WHERE COALESCE(height, num_floors) IS NOT NULL" \
    buildings.shp overture.geojson
```

**OpenStreetMap export from Overpass** (heights are text like `"21 m"`; field names
with `:` need double quotes):

```sh
ogr2ogr -f "ESRI Shapefile" -t_srs EPSG:4326 -dialect SQLite \
    -sql "SELECT geometry,
          COALESCE(CAST(height AS REAL), CAST(\"building:levels\" AS REAL) * 3.0) AS altura
          FROM export WHERE COALESCE(height, \"building:levels\") IS NOT NULL" \
    buildings.shp export.geojson
```

**Data with floors only:** use `FLOORS * 3.0 AS altura`. 3 m per floor is a typical
value; add a little (for example `FLOORS * 3.0 + 2`) to cover roofs, water tanks and
railings.

**Heights above sea level** (some LiDAR products): the app needs height above the
ground. Use a field that is already relative to the ground, or subtract the ground
height before you import.

### 4. (Optional) Merge several sources

Convert each source to its own shapefile with step 3, then add them together:

```sh
ogr2ogr -append -update buildings.shp more_buildings.shp
```

Where sources overlap, the app uses the tallest building it finds, so double
buildings are safe. If one source is better in part of the area, cut the other
sources out of that part first (for example in QGIS); otherwise all of them count.

### 5. Build the local data

Keep the old file, then build the new one. `--source` is the name and licence the app
shows:

```sh
mv city_buildings.sqlite city_buildings.sqlite.bak     # if you have one
.venv/bin/python build_city.py buildings.shp --source "Overture Maps buildings (ODbL)"
```

It prints how many buildings it kept and how many it skipped (no height or not a
polygon). Many skipped buildings means many buildings without a height: see
"How the app uses the local data" above.

### 6. Clear what was made from the old data

```sh
rm -r city_tiles                  # map tiles drawn from the old buildings
rm city_ground_*.npz              # ground heights, only if the area changed
```

Analyzed missions in `missions/` are redone automatically, because the data name or
area changed. Only if you rebuilt with the **same** `--source` name and the same
area, delete `missions/` too (you need internet to analyze them again).

### 7. Start the app and check

```sh
./run_mid.sh
```

- The terminal shows `city data: <your --source name>`. With internet, it downloads the
  ground heights once and draws the map tiles in the background.
- In the layers menu (top right of the map) turn on **City buildings (m ASL)**, zoom in
  and click a few buildings you know: the popup shows the roof height above sea level
  (or the building height, until the ground heights are downloaded). The map credits
  show your `--source` name.
- Load a mission and compare **Buildings: city data** with **Buildings: highest of both**
  and **Open Buildings only**. Big differences mean one of the sources is wrong there.
- Heights over 250 m are marked as suspect (probably a data error).

To go back to the old data: `mv city_buildings.sqlite.bak city_buildings.sqlite` and
repeat step 6.
