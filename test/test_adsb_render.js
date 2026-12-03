const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function setup() {
    const markers = new Set();
    const lines = new Set();
    const calls = { icon: 0, move: 0, opacity: 0 };
    // the status box parts, by class: adsb-status, adsb-dot, adsb-place, adsb-range, adsb-anim
    const ui = {};
    const element = (tag, className) => {
        const classes = new Set(String(className || "").split(" ").filter(Boolean));
        const el = {
            tag, style: {}, textContent: "", title: "", hidden: false,
            get className() { return [...classes].join(" "); },
            set className(v) { classes.clear(); String(v).split(" ").filter(Boolean).forEach(c => classes.add(c)); },
            classList: { toggle(c, on) { (on ?? !classes.has(c)) ? classes.add(c) : classes.delete(c); },
                         contains: c => classes.has(c) }
        };
        if (className) ui[String(className).split(" ")[0].replace("adsb-", "")] = el;
        return el;
    };
    const status = new Proxy({}, { get: (_, k) => ui.status[k], set: (_, k, v) => (ui.status[k] = v, true) });
    const layer = {
        addTo() { return this; },
        removeLayer(item) { markers.delete(item); lines.delete(item); },
        clearLayers() { markers.clear(); lines.clear(); }
    };
    const L = {
        layerGroup: () => layer,
        control: () => ({ addTo() { this.onAdd(); } }),
        DomUtil: { create: (tag, className) => element(tag, className) },
        DomEvent: { disableClickPropagation() {} },
        latLng: center => ({ toBounds: meters => ({ center, meters }) }),
        polyline(points) {
            return {
                points,
                addTo() { lines.add(this); return this; },
                setLatLngs(next) { this.points = next; }
            };
        },
        divIcon(options) { calls.icon++; return { options }; },
        marker([lat, lng], options) {
            return {
                options,
                addTo() { markers.add(this); return this; },
                getLatLng() { return { lat, lng }; },
                setLatLng(position) { calls.move++; [lat, lng] = position; },
                setIcon(icon) { this.options.icon = icon; },
                setOpacity(opacity) { calls.opacity++; this.options.opacity = opacity; }
            };
        }
    };
    const window = {};
    let now = 0;
    const timers = new Map();
    const clock = {
        performance: { now: () => now },
        setTimeout(fn, delay) { timers.set(fn, now + delay); return fn; },
        clearTimeout(fn) { timers.delete(fn); }
    };
    function advance(ms) {
        now += ms;
        for (const [fn, due] of [...timers]) {
            if (due <= now) {
                timers.delete(fn);
                fn();
            }
        }
    }
    const map = { fitBounds(bounds) { this.fitted = bounds; } };
    const context = vm.createContext({ window, L, map, ...clock });
    for (const file of ["adsb_icons.js", "adsb.js"]) {
        vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "static", file), "utf8"), context);
    }
    const { ADSB } = window;
    ADSB.init(map);
    return { ADSB, markers, lines, calls, status, ui, map, advance, context };
}

test("ADS-B estimate styles preserve the report and project by the position age plus extra latency", () => {
    const { ADSB, markers, lines, ui } = setup();
    const aircraft = { id: "test01", lat: 0, lon: 179.999, track: 90, speed_mps: 100,
                       age_ms: 1000, stale_in_ms: 4000, expire_in_ms: 14000, quality: "fresh" };
    const render = (style) => ADSB.render({
        source: "adsb.fi", active: true, status: "connected", aircraft: [aircraft],
        settings: { animate_aircraft: "yes", estimated_position_style: style,
                    estimated_position_extra_latency_ms: "500" }
    });
    render("vector");
    const [reported, estimate] = [...markers];
    assert.deepEqual(reported.getLatLng(), { lat: 0, lng: aircraft.lon });
    const displayedDistance = (estimate.getLatLng().lng - aircraft.lon) * Math.PI / 180 * 6371000;
    assert.ok(Math.abs(displayedDistance - 150) < 0.01);
    assert.equal([...lines][0].points[1][1], estimate.getLatLng().lng);
    assert.equal(ui.anim.hidden, true);
    assert.equal(ui["estimate-legend"].hidden, false);
    render("label");
    assert.equal(lines.size, 0);
    assert.match(estimate.options.icon.options.html, /Est\. 1\.5 s/);
    render("marker");
    assert.doesNotMatch(estimate.options.icon.options.html, /Est\. 1\.5 s/);
    render("off");
    assert.equal(markers.size, 1);
    assert.notEqual(reported.getLatLng().lng, aircraft.lon);
    assert.equal(ui.anim.hidden, false);
});

test("ADS-B estimates disappear at their age limit and require an airborne report with a track", () => {
    const { ADSB, markers, lines, advance } = setup();
    const aircraft = { id: "test01", lat: 1, lon: 2, track: 90, speed_mps: 100,
                       age_ms: 1500, stale_in_ms: 3500, expire_in_ms: 13500, quality: "fresh" };
    const render = (report) => ADSB.render({
        source: "adsb.fi", active: true, status: "connected", aircraft: [report],
        settings: { estimated_position_style: "vector", estimated_position_max_age_ms: "2000" }
    });
    render(aircraft);
    assert.equal(markers.size, 2);
    advance(500);
    assert.equal(markers.size, 1);
    assert.equal(lines.size, 0);
    for (const fields of [{ track: null }, { speed_mps: null }, { on_ground: true }, { quality: "stale" }]) {
        render({ ...aircraft, ...fields });
        assert.equal(markers.size, 1);
    }
    render(aircraft);
    ADSB.clear();
    assert.equal(markers.size, 0);
    assert.equal(lines.size, 0);
});

test("demo markers update only on change, dim when stale and disappear on expiry", () => {
    const { ADSB, markers, calls, status, ui, map } = setup();
    const aircraft = { id: "demo01", lat: 1, lon: 2, altitude_m: 1250, icon_type: "light" };
    const data = {
        source: "simulation", demo: true, active: true, status: "fresh",
        settings: { icon_style: "auto", show_connection_status: "yes", show_altitude: "yes",
                    icon_opacity: "0.8", stale_icon_opacity: "0.5" },
        aircraft: [aircraft, { ...aircraft, id: "high", altitude_m: 4500 }]
    };
    ADSB.render(data);
    ADSB.render(data);
    assert.equal(markers.size, 1);
    assert.deepEqual(calls, { icon: 1, move: 0, opacity: 0 });
    aircraft.lat++;
    aircraft.altitude_m++;
    ADSB.render({ ...data, status: "stale" });
    assert.deepEqual(calls, { icon: 2, move: 1, opacity: 1 });
    assert.equal([...markers][0].options.opacity, 0.4);
    assert.equal(ui.dot.className, "adsb-dot wait");
    assert.equal(ui.place.textContent, "DEMO");
    assert.equal(ui.anim.hidden, true);   // demo aircraft do not move
    ADSB.render({ ...data, status: "expired" });
    assert.equal(markers.size, 0);
    assert.equal(ui.dot.className, "adsb-dot bad");
    ADSB.render(data);
    ADSB.render({ ...data, source: "external" });
    assert.equal(markers.size, 0);
    assert.equal(status.style.display, "none");

    ADSB.render({
        ...data, source: "adsb.fi", demo: false, status: "rate_limited", center: [60, 25],
        aircraft: [{ ...aircraft, bearing: 270, quality: "stale" }]
    });
    assert.equal(markers.size, 1);
    assert.equal([...markers][0].options.opacity, 0.4);
    assert.equal(ui.dot.className, "adsb-dot wait");
    assert.match(status.title, /adsb.fi is limiting requests/);
    assert.match(status.title, /Information only, not for avoiding traffic. Data: adsb.fi/);
    assert.equal(ui.anim.hidden, false);
    assert.equal(map.fitted, undefined);
    ui.place.onclick();
    assert.deepEqual(map.fitted, {center: [60, 25], meters: 20000});
});

test("a delayed snapshot cannot display an already expired marker", async () => {
    const { ADSB, markers, calls, status, advance, context } = setup();
    const adsbbtn = { classList: { toggle(name, on) { this.on = on; } } };
    Object.assign(context, {
        ADSB,
        AbortSignal,
        $: id => ({ adsbbtn })[id],
        fetch: async () => ({
            ok: true,
            async json() {
                advance(500);
                return {
                    source: "adsb.fi", active: true, status: "connected",
                    settings: {refresh_ms: "60000"},
                    aircraft: [{id: "old", lat: 1, lon: 2, altitude_m: 300,
                                quality: "stale", stale_in_ms: 0, expire_in_ms: 100}]
                };
            }
        })
    });
    const app = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
    const loop = app.slice(app.indexOf("let adsbTimer = null"),
                           app.indexOf("if (window.ADSB) adsbOverlayLoop();"));
    await vm.runInContext(loop + "\nadsbOverlayLoop()", context);
    assert.equal(calls.icon, 0);
    assert.equal(markers.size, 0);
    assert.match(status.title, /0 aircraft shown/);
    assert.equal(adsbbtn.hidden, false);
    assert.equal(adsbbtn.classList.on, true);
});

test("live markers age independently between 60-second polls", () => {
    const { ADSB, markers, status, advance } = setup();
    const sample = {lat: 1, lon: 2, altitude_m: 300, quality: "fresh"};
    const data = {
        source: "adsb.fi", active: true, status: "connected", settings: {refresh_ms: "60000"},
        aircraft: [
            {...sample, id: "older", stale_in_ms: 3000, expire_in_ms: 13000},
            {...sample, id: "newer", stale_in_ms: 5000, expire_in_ms: 15000}
        ]
    };
    const opacity = () => [...markers].map(marker => marker.options.opacity);
    ADSB.render(data);
    advance(2999);
    assert.deepEqual(opacity(), [1, 1]);
    advance(1);
    assert.deepEqual(opacity(), [0.35, 1]);
    advance(2000);
    assert.deepEqual(opacity(), [0.35, 0.35]);
    advance(8000);
    assert.deepEqual(opacity(), [0.35]);
    advance(2000);
    assert.equal(markers.size, 0);
    assert.match(status.title, /0 aircraft shown/);

    ADSB.render(data);
    advance(2000);
    ADSB.render({...data, aircraft: [data.aircraft[1]]});
    advance(1000);
    assert.deepEqual(opacity(), [1]);
    ADSB.clear();
    advance(5000);
    assert.equal(markers.size, 0);
});

test("live status names the airport and explains an unknown code", () => {
    const { ADSB, ui, status } = setup();
    const base = { source: "adsb.fi", active: true, aircraft: [], settings: {} };
    ADSB.render({ ...base, status: "connected", airport: { code: "SABE" }, center: [-34.56, -58.42] });
    assert.equal(ui.dot.className, "adsb-dot ok");
    assert.equal(ui.place.textContent + " " + ui.range.textContent, "SABE · 10 k");
    assert.equal(status.style.display, "");
    ADSB.render({ ...base, status: "unknown_airport", airport: { code: "ZZZ" }, center: null });
    assert.equal(ui.dot.className, "adsb-dot bad");
    assert.equal(ui.place.textContent, "ZZZ");
    assert.match(status.title, /Unknown airport code ZZZ: set config.ini \[adsb\] airport/);
    ADSB.render({ ...base, status: "unknown_airport", airport: { code: "<b>" }, center: null });
    assert.equal(ui.place.textContent, "?");
    ADSB.render({ ...base, active: false, status: "waiting" });
    assert.equal(status.style.display, "none");
});

test("live aircraft move along their track between updates (dead reckoning)", () => {
    const { ADSB, markers, advance } = setup();
    const settings = { refresh_ms: "60000", animate_aircraft: "yes", animation_fps: "30", show_bearing: "yes" };
    const plane = { id: "a1", lat: 0, lon: 0, altitude_m: 300, track: 90, speed_mps: 100,
                    bearing: 90, age_ms: 1000, quality: "fresh", stale_in_ms: 4000, expire_in_ms: 14000 };
    const data = { source: "adsb.fi", active: true, status: "connected", center: [0, -0.01],
                   settings, aircraft: [plane] };
    ADSB.setOrigin([0, -0.01]);   // the drone, west of the aircraft
    ADSB.render(data, 0);
    const [marker] = markers;
    const metresEast = () => marker.getLatLng().lng * 111195;
    assert.ok(Math.abs(metresEast() - 100) < 0.5, metresEast());   // 1 s old at 100 m/s
    assert.ok(Math.abs(marker.getLatLng().lat) < 1e-9);
    for (let i = 0; i < 60; i++) advance(1000 / 30);                // two seconds of frames
    assert.ok(Math.abs(metresEast() - 300) < 5, metresEast());
    assert.match(marker.options.icon.options.html, /090°/);

    ADSB.render({ ...data, settings: { ...settings, animate_aircraft: "no" } }, 2000);
    assert.equal(marker.getLatLng().lng, 0);
    advance(1000);
    assert.equal(marker.getLatLng().lng, 0);

    ADSB.render({ ...data, aircraft: [{ ...plane, speed_mps: null }] }, 3000);
    assert.equal(marker.getLatLng().lng, 0);
});

test("live status says how many aircraft the filters hid, and why", () => {
    const { ADSB, status } = setup();
    ADSB.render({ source: "adsb.fi", active: true, status: "connected", aircraft: [], center: [0, 0],
                  airport: { code: "SABE" }, settings: { display_radius_km: "10", max_altitude_m: "3000" },
                  hidden: { ground: 3, altitude: 1, old: 1 } });
    assert.match(status.title,
        /0 aircraft shown · hidden: 3 on the ground, 1 above 3000 m, 1 with an old position/);
    ADSB.render({ source: "adsb.fi", active: true, status: "connected", aircraft: [], center: [0, 0],
                  settings: {}, hidden: {} });
    assert.doesNotMatch(status.title, /hidden/);
});

test("altitude labels: metres ASL, GND on the ground, ~ for uncorrected pressure altitude", () => {
    const { ADSB, markers } = setup();
    const settings = { show_altitude: "yes", show_bearing: "no", max_altitude_m: "3000" };
    const base = { lat: 0, lon: 0, quality: "fresh", stale_in_ms: 5000, expire_in_ms: 15000, age_ms: 0 };
    ADSB.render({ source: "adsb.fi", active: true, status: "connected", center: [0, 0], settings, aircraft: [
        { ...base, id: "g", altitude_m: 1195.4, altitude_source: "gnss" },
        { ...base, id: "p", altitude_m: 0, on_ground: true, altitude_source: "ground" },
        { ...base, id: "b", altitude_m: 304.8, altitude_source: "baro" }] });
    const html = [...markers].map(m => m.options.icon.options.html).join("\n");
    assert.match(html, /<div>1195<\/div>/);
    assert.match(html, /<div>GND<\/div>/);
    assert.match(html, /<div>~305<\/div>/);
});

test("by default aircraft move on every frame (no rate cap)", () => {
    const { ADSB, markers, advance } = setup();
    const plane = { id: "a1", lat: 0, lon: 0, altitude_m: 300, track: 90, speed_mps: 100, age_ms: 0,
                    quality: "fresh", stale_in_ms: 8000, expire_in_ms: 15000 };
    ADSB.render({ source: "adsb.fi", active: true, status: "connected", center: [0, 0],
                  settings: { prediction_enabled: "off" }, aircraft: [plane] }, 0);   // the other setting: no effect
    const [marker] = markers, seen = new Set();
    for (let i = 0; i < 30; i++) { advance(16); seen.add(marker.getLatLng().lng); }
    assert.ok(seen.size >= 29, seen.size);   // a new position each frame
});

test("A switches the gliding off and on, and saves it", () => {
    const { ADSB, markers, ui, advance, context } = setup();
    const posts = [];
    context.fetch = (url, options) => { posts.push([url, JSON.parse(options.body)]); return Promise.resolve(); };
    const plane = { id: "a1", lat: 0, lon: 0, altitude_m: 300, track: 90, speed_mps: 100, age_ms: 0,
                    quality: "fresh", stale_in_ms: 8000, expire_in_ms: 15000 };
    ADSB.render({ source: "adsb.fi", active: true, status: "connected", center: [0, 0],
                  settings: {}, aircraft: [plane] }, 0);
    const [marker] = markers;
    assert.equal(ui.anim.textContent, "A");
    assert.equal(ui.anim.classList.contains("on"), true);
    advance(1000);
    assert.ok(marker.getLatLng().lng > 0);
    ui.anim.onclick();
    assert.equal(ui.anim.classList.contains("on"), false);
    assert.equal(marker.getLatLng().lng, 0);          // back on the reported position
    advance(1000);
    assert.equal(marker.getLatLng().lng, 0);          // and it stays there
    ui.anim.onclick();
    assert.equal(ui.anim.classList.contains("on"), true);
    assert.ok(marker.getLatLng().lng > 0);
    assert.deepEqual(posts, [["/api/adsb", { animate: false }], ["/api/adsb", { animate: true }]]);
});

test("bearing on the label is from the drone; none without a drone position", () => {
    const { ADSB, markers } = setup();
    const settings = { show_bearing: "yes", show_altitude: "yes", animate_aircraft: "no" };
    const data = { source: "adsb.fi", active: true, status: "connected", center: [5, 5], settings,
                   aircraft: [{ id: "a1", lat: 0, lon: 0, altitude_m: 300, bearing: 123, age_ms: 0,
                                quality: "fresh", stale_in_ms: 8000, expire_in_ms: 15000 }] };
    const html = () => [...markers][0].options.icon.options.html;
    ADSB.render(data, 0);
    assert.doesNotMatch(html(), /°/);                 // no drone: no bearing (not the airport's)
    ADSB.setOrigin([0.01, 0]);                         // drone 1.1 km north of the aircraft
    ADSB.render(data, 0);
    assert.match(html(), /<div>180°<\/div>/);
    ADSB.setOrigin([0, 0.01]);                         // drone to the east
    ADSB.render(data, 0);
    assert.match(html(), /<div>270°<\/div>/);
    ADSB.setOrigin(null);
    ADSB.render(data, 0);
    assert.doesNotMatch(html(), /°/);
});
