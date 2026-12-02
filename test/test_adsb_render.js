const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function setup() {
    const markers = new Set();
    const calls = { icon: 0, move: 0, opacity: 0 };
    const status = { style: {}, classList: { toggle() {} } };
    const message = {};
    const button = {};
    const layer = {
        addTo() { return this; },
        removeLayer(marker) { markers.delete(marker); },
        clearLayers() { markers.clear(); }
    };
    const L = {
        layerGroup: () => layer,
        control: () => ({ addTo() { this.onAdd(); } }),
        DomUtil: { create: tag => ({ div: status, span: message, button })[tag] },
        DomEvent: { disableClickPropagation() {} },
        latLng: center => ({ toBounds: meters => ({ center, meters }) }),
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
    return { ADSB, markers, calls, status, message, button, map, advance, context };
}

test("demo markers update only on change, dim when stale and disappear on expiry", () => {
    const { ADSB, markers, calls, status, message, button, map } = setup();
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
    assert.match(message.innerHTML, /Stale/);
    ADSB.render({ ...data, status: "expired" });
    assert.equal(markers.size, 0);
    assert.match(message.innerHTML, /Expired/);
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
    assert.match(message.innerHTML, /ADS-B LIVE · Provider rate limit/);
    assert.match(message.innerHTML, /href="https:\/\/adsb\.fi\//);
    assert.equal(map.fitted, undefined);
    assert.equal(button.hidden, false);
    button.onclick();
    assert.deepEqual(map.fitted, {center: [60, 25], meters: 20000});
});

test("a delayed snapshot cannot display an already expired marker", async () => {
    const { ADSB, markers, calls, message, advance, context } = setup();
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
    assert.match(message.innerHTML, /0 aircraft/);
    assert.equal(adsbbtn.hidden, false);
    assert.equal(adsbbtn.classList.on, true);
});

test("live markers age independently between 60-second polls", () => {
    const { ADSB, markers, message, advance } = setup();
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
    assert.match(message.innerHTML, /0 aircraft/);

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
    const { ADSB, message, status } = setup();
    const base = { source: "adsb.fi", active: true, aircraft: [], settings: {} };
    ADSB.render({ ...base, status: "connected", airport: { code: "SABE" }, center: [-34.56, -58.42] });
    assert.match(message.innerHTML, /ADS-B LIVE · SABE · 0 aircraft/);
    assert.equal(status.style.display, "");
    ADSB.render({ ...base, status: "unknown_airport", airport: { code: "ZZZ" }, center: null });
    assert.match(message.innerHTML, /Unknown airport code ZZZ: set config.ini \[adsb\] airport/);
    ADSB.render({ ...base, status: "unknown_airport", airport: { code: "<b>" }, center: null });
    assert.doesNotMatch(message.innerHTML, /<b>/);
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
    const { ADSB, message } = setup();
    ADSB.render({ source: "adsb.fi", active: true, status: "connected", aircraft: [], center: [0, 0],
                  airport: { code: "SABE" }, settings: { display_radius_km: "10", max_altitude_m: "3000" },
                  hidden: { ground: 3, altitude: 1, old: 1 } });
    assert.match(message.innerHTML,
        /SABE · 0 aircraft within 10 km · hidden: 3 on the ground, 1 above 3000 m, 1 with an old position/);
    ADSB.render({ source: "adsb.fi", active: true, status: "connected", aircraft: [], center: [0, 0],
                  settings: {}, hidden: {} });
    assert.doesNotMatch(message.innerHTML, /hidden/);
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
