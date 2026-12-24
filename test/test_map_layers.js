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

test("city buildings and outlines are on the map at every zoom, and nothing is cut out under an empty layer", () => {
    const ctx = vm.createContext({ Set, Math, BuildingTiles: function (url, name, options) { this.options = options; }, map: { hasLayer: () => true } });
    vm.runInContext(part("const MAP_MAX_ZOOM", "const ZOOM_BAR_MIN") + "const Z_CITY = 2, Z_OUTLINES = 3;"
        + part("let buildingOrder", "function hiddenTile(") + part("const SHAPES_ZOOM", "let outlineStamp")
        + "buildingLayers.city = cityLayer; cityCells = new Set(['0,0']);"
        + "this.out = { masksFor, layers: [cityLayer, outlineLayer], step: ZOOM_STEP, shapes: SHAPES_ZOOM };", ctx);
    const { masksFor, layers, step, shapes } = ctx.out;
    // static/leaflet.js: squares of Math.round(zoom) are used (_setView), and a layer takes all its
    // squares away when the zoom itself is under its minZoom (_pruneTiles). Until 0.585 the city stopped
    // at 12.5 and the outlines at 14.5: black from there on.
    assert.match(file("static/leaflet.js"), /_setView:function\(t,e,i,n\)\{var o=Math\.round\(e\)/);
    for (const { options } of layers) {
        for (let zoom = 3; zoom <= options.maxZoom; zoom += step) {
            assert.ok(zoom >= (options.minZoom || 0) && Math.round(zoom) <= options.maxZoom, `zoom ${zoom}`);
            assert.equal(masksFor("openbuildings", Math.round(zoom)).length, 1);
        }
    }
    assert.equal(shapes, Number(/^MIN_ZOOM = (\d+)/m.exec(file("lib/city.py"))[1]));   // real shapes from here on
});

test("building outlines are cut out where the city data is, and never cut the squares under them", () => {
    const on = new Set();
    const ctx = vm.createContext({ Set, Math, map: { hasLayer: l => on.has(l) } });
    vm.runInContext(part("let buildingOrder", "function hiddenTile(") + part("function wouldMask(", "map.on('layeradd")
        + "this.out = { masksFor, wouldMask, underCity, buildingLayers, order: o => { buildingOrder = o; }, cells: cityCells = new Set(['0,0']) };", ctx);
    const { masksFor, wouldMask, underCity, buildingLayers, order, cells } = ctx.out;
    for (const name of ["city", "openbuildings", "outlines"]) on.add(buildingLayers[name] = { options: { minZoom: 12 } });
    const masks = name => [...masksFor(name, 16)];
    order(["city", "openbuildings"]);
    assert.deepEqual(masks("outlines"), [cells]);          // same place as Open Buildings
    assert.deepEqual(masks("openbuildings"), [cells]);     // the outlines above it cut nothing away
    assert.deepEqual(masks("city"), []);
    assert.equal(wouldMask(buildingLayers.city, "outlines"), true);
    assert.equal(wouldMask(buildingLayers.outlines, "openbuildings"), false);
    // the app then also leaves out the outlines that overlap a city building at the edge of its squares (?city=)
    assert.equal(underCity(masksFor("outlines", 16)), true);
    on.delete(buildingLayers.city);
    assert.equal(underCity(masksFor("outlines", 16)), false);   // city layer off: every outline
    on.add(buildingLayers.city);
    for (const o of [["openbuildings"], ["all"]]) {
        order(o); assert.deepEqual(masks("outlines"), []); assert.deepEqual(masks("openbuildings"), []);
        assert.equal(underCity(masksFor("outlines", 16)), false);
    }
});

test("a layer drawn again asks for squares of whole zoom levels, and for none below its minZoom", () => {
    const asked = [], L = { Util: { template: u => u } };
    // Leaflet's GridLayer as far as redraw() goes; its own redraw() does not round (1.9.4)
    assert.match(file("static/leaflet.js"), /redraw:function\(\)\{[^}]*_clampZoom\(this\._map\.getZoom\(\)\)/);
    assert.match(file("static/leaflet.js"), /_setView:function\(t,e,i,n\)\{var o=Math\.round\(e\)/);
    L.GridLayer = function () {};
    L.GridLayer.prototype = {
        redraw() { asked.push(this._map.getZoom()); },
        _removeAllTiles() { asked.length = 0; },
        _setView(center, zoom) {
            const z = Math.round(zoom), on = z >= this.options.minZoom && z <= this.options.maxZoom ? z : undefined;
            if (on !== this._tileZoom) { this._tileZoom = on; if (on !== undefined) asked.push(on); }
        },
    };
    L.GridLayer.extend = own => Object.assign(Object.create(L.GridLayer.prototype), own);
    const ctx = vm.createContext({ L, map: {} });
    vm.runInContext(part("const BuildingTiles = ", "let appliedOrder") + "this.layer = BuildingTiles;", ctx);
    const { layer } = ctx;
    layer.options = { minZoom: 14.5, maxZoom: 22 };
    for (const [zoom, want] of [[15.5, [16]], [15.5, [16]], [16, [16]], [14.5, [15]], [14, []], [12.5, []]]) {
        layer._map = { getZoom: () => zoom, getCenter: () => null };
        layer.redraw();
        assert.deepEqual(asked, want, `zoom ${zoom}`);
    }
});

test("a square is a plain picture, a canvas only when something is cut out of it, and nothing is loaded for one that would not show", async () => {
    const asked = [], made = [];
    const element = kind => { const e = { kind, style: {}, ops: [] }; made.push(e);
        if (kind === "img") Object.defineProperty(e, "src", { set(u) { asked.push(u); e.url = u; }, get() { return e.url; } });
        if (kind === "canvas") e.getContext = () => ({ drawImage: (...a) => e.ops.push(["draw", ...a.slice(1)]), clearRect: (...a) => e.ops.push(["clear", ...a]) });
        return e; };
    const pic = { close() {} };
    let shown = true;
    // a map of 256 dots a square at zoom 0 = 1 degree a square here: the city's cells are quarters of a degree
    const ctx = vm.createContext({ Set, Math, Promise, Error, setTimeout, encodeURIComponent, AbortController, console,
        map: { hasLayer: () => shown, unproject: ([x, y]) => ({ lng: x / 256, lat: -y / 256 }), project: ([lat, lng]) => ({ x: lng * 256, y: -lat * 256 }) },
        document: { createElement: element }, Image: function () { return element("img"); }, window: { createImageBitmap: true }, createImageBitmap: async () => pic,
        fetch: async u => { asked.push(u); return { ok: true, blob: async () => ({}) }; },
        L: { GridLayer: { extend: o => o, prototype: {} }, Util: { template: (u, c) => u.replace("{z}/{x}/{y}", `${c.z}/${c.x}/${c.y}`), emptyImageUrl: "empty" } } });
    vm.runInContext(part("let buildingOrder", "// several changes come together at start")
        + ";cityCell = 0.25; cityKey = 'k'; buildingLayers.city = { options: {} }; buildingLayers.outlines = { options: {} };"
        + "this.out = { layer: (name, url) => Object.assign(Object.create(BuildingTiles), { _name: name, _url: url, getTileSize: () => ({ x: 256, y: 256 }) }),"
        + " cells: (c, box) => { cityCells = new Set(c); cityBox = box; } };", ctx);
    const { layer, cells } = ctx.out, at = (x, y) => ({ x, y, z: 14 });
    const square = (l, c) => new Promise((ok, no) => { const t = l.createTile(c, e => (e ? no(e) : setTimeout(() => ok(t)))); setTimeout(() => t.onload && t.onload()); });
    const outlines = layer("outlines", "/outlines/{z}/{x}/{y}.png?v=1");
    cells(["1,-1"], [1, -1, 1, -1]);   // one quarter of a degree, in the square 0/0
    const cut = await square(outlines, at(0, 0)), whole = await square(outlines, at(5, 5));
    assert.equal(cut.kind, "canvas");
    assert.deepEqual(cut.ops.map(([what, ...at]) => [what, ...at.map(v => v + 0)]), [["draw", 0, 0, 256, 256], ["clear", 64, 0, 64, 64]]);
    assert.equal(whole.kind, "img");
    assert.equal(whole.src, "/outlines/14/5/5.png?v=1&city=k");
    // all of the square is the city's: an empty one, nothing asked
    const all = []; for (let x = 0; x < 5; x++) for (let y = -4; y < 1; y++) all.push(x + "," + y);   // (and those it touches)
    cells(all, [0, -4, 4, 0]);
    const n = asked.length, none = await square(outlines, at(0, 0));
    assert.equal(none.kind, "div"); assert.equal(asked.length, n);
    // the city's own squares: nothing cuts them
    assert.equal((await square(layer("city", "/city/{z}/{x}/{y}.png"), at(0, 0))).kind, "img");
    // one that leaves the screen while it loads: the browser stops loading it, and the next one gets its turn
    const gone = outlines.createTile(at(6, 6), () => assert.fail("a square that left was shown"));
    outlines._cancelTile({ tile: gone });
    assert.equal(gone.src, "empty");
    assert.equal((await square(outlines, at(7, 7))).src, "/outlines/14/7/7.png?v=1&city=k");
});

test("squares come nearest first over all layers, what is beside the map last; no city square where the city has nothing", async () => {
    const asked = [], started = [];
    const element = kind => { const e = { kind, style: {}, remove() { e.gone = true; } };
        if (kind === "img") Object.defineProperty(e, "src", { set(u) { if (u !== "empty") { asked.push(u); started.push(e); } }, get() { return ""; } });
        return e; };
    const box = (a, b) => ({ min: { subtract: () => a, ...a }, max: { add: () => b, ...b }, overlaps: ([p, q]) => q[0] > a.x && p[0] < b.x && q[1] > a.y && p[1] < b.y });
    const grid = { _update() {}, _getTiledPixelBounds: () => box({ x: 0, y: 0 }, { x: 512, y: 512 }),
        _tileReady(coords) { this._tiles[this._tileCoordsToKey(coords)].loaded = 1000; } };
    const ctx = vm.createContext({ Set, Math, Promise, Error, setTimeout, encodeURIComponent, console,
        map: { hasLayer: () => true, unproject: ([x, y]) => ({ lng: x / 256, lat: -y / 256 }) }, document: { createElement: element },
        L: { bounds: (a, b) => ({ wide: [a, b] }), GridLayer: { extend: o => o, prototype: grid },
            Util: { template: (u, c) => u.replace("{z}/{x}/{y}", `${c.z}/${c.x}/${c.y}`), emptyImageUrl: "empty" } } });
    vm.runInContext(part("let buildingOrder", "// several changes come together at start")
        + ";cityCell = 1; buildingLayers.city = { options: {} };"
        + "this.out = { layer: (name, url) => Object.assign(Object.create(BuildingTiles), { _name: name, _url: url, _tiles: {}, getTileSize: () => ({ x: 256, y: 256 }) }),"
        + " city: c => { cityAll = new Set(c); }, appTiles };", ctx);
    const { layer, city, appTiles } = ctx.out, at = (x, y, z = 14) => ({ x, y, z });
    city(["0,-1", "1,-1", "0,-2", "1,-2", "2,-1", "2,-2", "0,0", "1,0", "2,0"]);
    const both = [layer("city", "/city/{z}/{x}/{y}.png"), layer("outlines", "/outlines/{z}/{x}/{y}.png")];
    for (const l of both) {
        l._update(null);
        assert.ok(l._getTiledPixelBounds(null).wide);                            // some around the map too
        for (const c of [at(2, 1), at(0, 0), at(1, 0), at(1, 1)]) l.createTile(c, () => {});   // 2/1 is beside the map
    }
    assert.ok(!layer("openbuildings", "https://example.org/{z}/{x}/{y}")._getTiledPixelBounds(null).wide);   // from the internet: only what is seen
    assert.equal(layer("city", "/city/{z}/{x}/{y}.png").createTile(at(9, 9), () => {}).kind, "div");
    for (let i = 0; i < started.length; i++) { started[i].onload(); await new Promise(r => setTimeout(r)); }
    // three were on their way at once, before the others were known
    assert.deepEqual(asked.slice(3), ["/outlines/14/0/0.png", "/outlines/14/1/0.png", "/city/14/1/1.png", "/outlines/14/1/1.png", "/outlines/14/2/1.png"]);
    assert.equal(asked.length, 8);
    // zooming on: what is not here yet of the zoom before is let go, what is here stays until the new ones are
    const l = both[1], old = () => ({ coords: at(3, 3, 13), el: Object.assign(element("img"), { _load: { cancelled: false } }) });
    const late = old(), here = { ...old(), loaded: 5 };
    l._tileZoom = 14; l._tiles = { late, here, now: { coords: at(3, 3), el: element("img") } };
    l._abortLoading();
    assert.deepEqual(Object.keys(l._tiles), ["here", "now"]);
    assert.ok(late.el._load.cancelled && late.el.gone);
    // shown at once, without coming up in 0.2 s
    l._tileCoordsToKey = () => "now"; l._tileReady(at(3, 3));
    assert.equal(l._tiles.now.loaded, 800);
    assert.equal(appTiles.running, 0);
});
