# Building data

uavmap uses **city data** where you have it: a building file on your computer, exact, and it works offline. Everywhere
else it uses **Google Open Buildings**, an estimate. All of this is in **Building data**, in the left panel.

> **Planning aid only.** Every dataset misses things (new buildings, masts, antennas, cranes,
> wires, trees) and some heights are estimates. Always check the route yourself.

[Buenos Aires](#buenos-aires) · [Another city](#another-city) · [Several datasets](#several-datasets) ·
[Downloaded areas](#downloaded-areas) · [Building outlines](#building-outlines) · [Where to get data](#where-to-get-building-data) ·
[Terminal](#from-a-terminal) · [How good is Open Buildings?](#how-good-is-open-buildings)

## Buenos Aires

**Linux:** the installer offers to download it.

**Windows:** download [tejido.zip](https://cdn.buenosaires.gob.ar/datosabiertos/datasets/secretaria-de-desarrollo-urbano/tejido-urbano/tejido.zip)
(Tejido Urbano, BA Data, CC BY 2.5 AR), then **Building data > Import file…**.

## Another city

1. Get a building file ([where](#where-to-get-building-data)): a **.zip** with a shapefile or GeoJSON inside, a
   **.geojson** or a **.geojsonl**. It must be in GPS coordinates (WGS84, SIRGAS, POSGAR 2007, ETRS89 or NAD83).
2. Click **Import file…** and pick it. uavmap shows what it found:

   | Field | What it is |
   |---|---|
   | **Height** | The field with the height in metres above the ground |
   | **Floors** | Used where a building has no height: floors × **m/floor** (3 m) |
   | **Name** | What the map credits show. Put the source and licence here |
   | **Use** | *Instead of the data you have*, or *added below* it |

3. Click **Import**. No restart needed.

**Remove** goes back to Open Buildings everywhere.

**Buildings without a height are not checked.** uavmap leaves them out and says how many. Open Buildings is not used
inside your data, so it does not fill the hole. More than 1 in 5 without a height? Use another source, or choose
**Route check > Buildings > Highest of both** and set `inside_city = earthengine` in `config.ini [earthengine]`.

### A file uavmap does not take

Other coordinates (UTM, Gauss-Krüger) or another format (GeoPackage, KML): open it in [QGIS](https://qgis.org/),
right-click the layer > Export > Save Features As > Format *GeoJSON*, CRS *EPSG:4326*. Then import that file.

Height in a field that uavmap does not find: rename the field to `height`.

## Several datasets

Import the next file with **Use: added below the data you have**. The list shows them, the highest first.

- Where two cover the same place, the higher one wins. The lower one only fills the gaps at its edge.
- **↑ ↓** change the order. **✕** removes one. **Remove** removes them all.
- The data from before your last change stays in the data folder, as `city_buildings.sqlite.bak`.

## Downloaded areas

Outside the city data every new check asks Earth Engine, and on a long flight that is most of the wait. A downloaded area
keeps the heights of a box on your computer: checks inside it take seconds, and work offline.

1. Press **This mission's area** (home and the route, 500 m more on every side) or **Draw a box**.
2. Look at the size, then press **Download**.

- Up to 5,000 km² each (70 x 70 km). About 130 MB on the disk per 1,000 km².
- A stopped download goes on with **▶**. The area is used when it is complete.
- One large area is better than several small ones: a ray must lie inside one area.
- An area is used only with the ground heights it was downloaded with (FABDEM or Copernicus).
- **Map and graph > Downloaded areas on the map** shows them as boxes.
- To copy them to another computer: [MANUAL.md](MANUAL.md#fly-without-internet).

### Building outlines

Open Buildings 2.5D has heights but no shapes: it is made of 4 m squares, so a roof is a blurred patch. Google has the sharp
shapes in another dataset, Open Buildings v3, without heights. uavmap puts the two together: each outline gets one height, from
the 2.5D squares inside it.

**To get them:**

1. Open a mission in the place you want, or move the map there.
2. **Building data > This mission's area** or **Draw a box**, then **Download**. The heights come first, then the outlines.
3. An area you already have, without outlines: press **+ outlines** in its row.
4. They are on the map at once: zoom in to see them well. To turn them on or off: layers button, top right > **Building outlines (downloaded areas)**.

You do not see them? **Map and graph > Map shows** must include Open Buildings. Inside the city data its own buildings are shown.

- For the map and the height at the mouse only. **The checks do not use them.**
- Many buildings have no outline: there you see the squares.
- Google has outlines for Africa, Latin America, the Caribbean, and South and Southeast Asia.

## Where to get building data

| Source | Covers | Heights | Licence |
|---|---|---|---|
| [Tejido Urbano](https://cdn.buenosaires.gob.ar/datosabiertos/datasets/secretaria-de-desarrollo-urbano/tejido-urbano/tejido.zip) (GCBA) | City of Buenos Aires | Every building | CC BY 2.5 AR |
| [Overture Maps](https://overturemaps.org/) | World | Where known, often missing outside big cities | ODbL |
| [OpenStreetMap](https://overpass-turbo.eu/) | World | Where mappers added them | ODbL |
| [GlobalBuildingAtlas](https://github.com/zhu-xlab/GlobalBuildingAtlas) | World | Estimated for almost every building | CC BY-NC 4.0, **non-commercial** |
| [Microsoft footprints](https://github.com/microsoft/GlobalMLBuildingFootprints) | Most of the world | Estimated for some buildings | ODbL |
| [EUBUCCO](https://eubucco.com/) | EU and Switzerland | About three quarters of the buildings | Mostly ODbL |
| Argentina: [datos.gob.ar](https://datos.gob.ar/acerca/seccion/datos-geoespaciales), [Córdoba](https://gobiernoabierto.cordoba.gob.ar/data/datos-abiertos), [Rosario](https://datos.rosario.gob.ar/), [Mendoza](https://datos.ciudaddemendoza.gob.ar/) | Varies | Look for a height or floors field | Varies |

- **Overture:** `pip install overturemaps`, then
  `overturemaps download --bbox=WEST,SOUTH,EAST,NORTH -f geojson --type=building -o buildings.geojson`.
  Fields: `height` and `num_floors`.
- **OpenStreetMap:** in overpass-turbo, query `building` in your area, then Export > GeoJSON. Fields: `height` and
  `building:levels`. Overture includes it.
- Your area's box (west, south, east, north): [bboxfinder.com](http://bboxfinder.com/). A city, not a whole country.

Non-commercial data must not be used for paid work.

## From a terminal

Linux, in the app folder. Restart uavmap afterwards.

```sh
.venv/bin/python lib/build_city.py --download-ba          # Buenos Aires
.venv/bin/python lib/build_city.py buildings.zip          # a file; --source "name (licence)"
.venv/bin/python lib/build_city.py more.geojson --add     # added below the data you have
.venv/bin/python lib/build_city.py --list                 # the datasets, the highest first
```

Windows: close uavmap, then drop the file on the uavmap icon.

## How good is Open Buildings?

Measured against the Buenos Aires city data, roofs only, in metres:

| | Average | Off by | More than 5 m too low |
|---|---|---|---|
| All roofs | 8.7 too high | 9.3 | 2.0 % |
| Roofs of 20 m and more | 10.1 too high | 13.9 | **12.5 %** |

So it is usually on the safe side, but some tall buildings are too low. Use city data where you can get it.

**Why the checks do not use the outlines.** With them the heights are no better, only the shapes:

| Where there is an outline | Average | Off by | More than 5 m too low |
|---|---|---|---|
| Squares, all roofs | 8.8 too high | 9.1 | 1.2 % |
| Outlines, all roofs | 9.4 too high | 9.8 | 1.0 % |
| Squares, roofs of 20 m and more | 11.2 too high | 14.0 | 9.5 % |
| Outlines, roofs of 20 m and more | 11.0 too high | 13.9 | 9.3 % |

- Only 64 % of the roof area has an outline, and 48 % of the roofs of 20 m and more. Where Google misses a building,
  cutting the squares at the outlines would take a real obstacle away.
- Outlines and squares lie a few metres off the city data (outlines 2.5 m to the north in most of the city, squares about
  4 m to the north), because of the satellite pictures they come from.

Compare your own area: `.venv/bin/python test/outlines_vs_city.py`.
Compare an area with Earth Engine: `.venv/bin/python lib/areas.py compare MISSION_FILE`.
