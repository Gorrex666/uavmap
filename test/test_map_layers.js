// Building layers on the map: at every zoom step, where Open Buildings is cut out the city layer is
// shown, and nowhere are both missing (node --test test/test_map_layers.js).
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const file = name => fs.readFileSync(path.join(__dirname, "..", name), "utf8");
const app = file("static/app.js");
const part = (from, to) => {
    assert.ok(app.includes(from) && app.indexOf(to) > app.indexOf(from), `${from} ... ${to}`);
    return app.slice(app.indexOf(from), app.indexOf(to));
};

test("the city area is never black between two zoom levels", () => {
    const ctx = vm.createContext({ Set, Math, BuildingTiles: function (url, name, options) { this.options = options; }, map: { hasLayer: () => true } });
    vm.runInContext(part("const MAP_MAX_ZOOM", "const ZOOM_BAR_MIN") + "const Z_CITY = 2;"
        + part("let buildingOrder", "function hiddenTile(") + part("const CITY_TILE_ZOOM", "// ---- building outlines of the downloaded areas")
        + "buildingLayers.city = cityLayer; cityCells = new Set(['0,0']);"
        + "this.out = { masksFor, min: cityLayer.options.minZoom, max: cityLayer.options.maxZoom, step: ZOOM_STEP };", ctx);
    const { masksFor, min, max, step } = ctx.out;
    // static/leaflet.js: squares of Math.round(zoom) are used (_setView), and a layer takes all its
    // squares away when the zoom itself is under its minZoom (_pruneTiles)
    assert.match(file("static/leaflet.js"), /_setView:function\(t,e,i,n\)\{var o=Math\.round\(e\)/);
    let shown = 0, black = [];
    for (let zoom = 3; zoom <= max; zoom += step) {
        const squares = Math.round(zoom), city = zoom >= min && squares >= min && squares <= max;
        const cut = masksFor("openbuildings", squares).length > 0;
        if (cut !== city) black.push(zoom);
        if (city) shown++;
    }
    assert.deepEqual(black, []);
    assert.ok(shown > 10);
    // the app draws nothing in squares below city.py's MIN_ZOOM
    const drawn = Number(/^MIN_ZOOM = (\d+)/m.exec(file("city.py"))[1]);
    assert.equal(Math.round(min), drawn);
});

test("building outlines are cut out where the city data is, and never cut the squares under them", () => {
    const on = new Set();
    const ctx = vm.createContext({ Set, Math, map: { hasLayer: l => on.has(l) } });
    vm.runInContext(part("let buildingOrder", "function hiddenTile(") + part("function wouldMask(", "map.on('layeradd")
        + "this.out = { masksFor, wouldMask, buildingLayers, order: o => { buildingOrder = o; }, cells: cityCells = new Set(['0,0']) };", ctx);
    const { masksFor, wouldMask, buildingLayers, order, cells } = ctx.out;
    for (const name of ["city", "openbuildings", "outlines"]) on.add(buildingLayers[name] = { options: { minZoom: 12 } });
    const masks = name => [...masksFor(name, 16)];
    order(["city", "openbuildings"]);
    assert.deepEqual(masks("outlines"), [cells]);          // same place as Open Buildings
    assert.deepEqual(masks("openbuildings"), [cells]);     // the outlines above it cut nothing away
    assert.deepEqual(masks("city"), []);
    assert.equal(wouldMask(buildingLayers.city, "outlines"), true);
    assert.equal(wouldMask(buildingLayers.outlines, "openbuildings"), false);
    for (const o of [["openbuildings"], ["all"]]) { order(o); assert.deepEqual(masks("outlines"), []); assert.deepEqual(masks("openbuildings"), []); }
});
