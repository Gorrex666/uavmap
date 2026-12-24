const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function setup({ frames = false } = {}) {
    const markers = new Set();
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
        removeLayer(marker) { markers.delete(marker); },
        clearLayers() { markers.clear(); }
    };
    const L = {
        layerGroup: () => layer,
        control: () => ({ addTo() { this.onAdd(); } }),
        DomUtil: { create: (tag, className) => element(tag, className) },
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
    const timers = new Map(), cleared = [];
    const clock = {
        performance: { now: () => now },
        setTimeout(fn, delay) { timers.set(fn, now + delay); return fn; },
        clearTimeout(fn) { cleared.push(fn); timers.delete(fn); }
    };
    if (frames) {   // a browser's screen frames, numbered from 1001
        let id = 1000;
        clock.requestAnimationFrame = () => ++id;
        clock.cancelAnimationFrame = () => {};
    }
    function advance(ms) {
        now += ms;
        for (const [fn, due] of [...timers]) {
            if (due <= now) {
                timers.delete(fn);
                fn();
            }
        }
    }
    const map = {
        zoom: 17,
        getZoom() { return this.zoom; },
        on(event, listener) { this[event] = listener; },
        setZoom(zoom) { this.zoom = zoom; this.zoomend(); },
        fitBounds(bounds) { this.fitted = bounds; }
    };
    const context = vm.createContext({ window, L, map, ...clock });
    for (const file of ["adsb_icons.js", "adsb.js"]) {
        vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "static", file), "utf8"), context);
    }
    const { ADSB } = window;
    ADSB.init(map);
    return { ADSB, markers, calls, status, ui, map, advance, context, cleared };
}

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
    assert.match(status.title, /adsb.fi: limiting requests/);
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
    const settings = { refresh_ms: "60000", animate_aircraft: "yes", aircraft_icon_rate: "30", show_bearing: "yes" };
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

test("the estimate diamond leads the displayed aircraft by the configured time", () => {
    const { ADSB, markers, advance, status } = setup();
    const plane = { id: "a1", lat: 0, lon: 0, altitude_m: 300, track: 90, speed_mps: 100,
                    age_ms: 1000, quality: "fresh", stale_in_ms: 4000, expire_in_ms: 14000 };
    const data = { source: "adsb.fi", active: true, status: "connected", aircraft: [plane] };
    const leadMetres = () => {
        const [aircraft, diamond] = markers;
        return (diamond.getLatLng().lng - aircraft.getLatLng().lng) * 111195;
    };

    ADSB.render(data);
    assert.equal(markers.size, 2);
    assert.match([...markers][1].options.icon.options.html, /adsb-lead-diamond/);
    assert.match(status.title, /1 aircraft shown/);
    assert.ok(Math.abs(leadMetres() - 33) < 0.05);
    advance(1000);
    assert.ok(Math.abs(leadMetres() - 33) < 0.05);

    ADSB.render({ ...data, settings: { aircraft_position_lead_ms: "500", animate_aircraft: "no" } });
    assert.equal([...markers][0].getLatLng().lng, 0);
    assert.ok(Math.abs(leadMetres() - 50) < 0.05);
    advance(4000);
    assert.equal(markers.size, 1);

    ADSB.render({ ...data, settings: { aircraft_position_lead_ms: "0" } });
    assert.equal(markers.size, 1);
    ADSB.render({ ...data, aircraft: [{ ...plane, track: null }] });
    assert.equal(markers.size, 1);
    ADSB.render({ ...data, aircraft: [{ ...plane, on_ground: true }] });
    assert.equal(markers.size, 1);
    ADSB.render(data);
    ADSB.render({ ...data, aircraft: [] });
    assert.equal(markers.size, 0);
});

test("the estimate diamond appears from zoom 17 and follows zoom changes without a new report", () => {
    const { ADSB, markers, map } = setup();
    const plane = { id: "a1", lat: 0, lon: 0, altitude_m: 300, track: 90, speed_mps: 100,
                    age_ms: 1000, quality: "fresh", stale_in_ms: 4000, expire_in_ms: 14000 };
    map.setZoom(16.5);
    ADSB.render({ source: "adsb.fi", active: true, status: "connected", aircraft: [plane] });
    const [aircraft] = markers;
    assert.equal(markers.size, 1);
    map.setZoom(17);
    assert.equal(markers.size, 2);
    map.setZoom(18);
    assert.equal(markers.size, 2);
    map.setZoom(16.5);
    assert.deepEqual([...markers], [aircraft]);
    ADSB.clear();
    map.setZoom(17);
    assert.equal(markers.size, 0);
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

test("a new report is blended in over smoothing_ms instead of jumping", () => {
    const { ADSB, markers, advance } = setup();
    const east = m => m.getLatLng().lng * 111195;
    const plane = { id: "a1", lat: 0, lon: 0, altitude_m: 300, track: 90, speed_mps: 100, age_ms: 0,
                    quality: "fresh", stale_in_ms: 8000, expire_in_ms: 15000 };
    const data = (p, settings = {}) => ({ source: "adsb.fi", active: true, status: "connected",
                                          center: [0, 0], settings, aircraft: [p] });
    ADSB.render(data(plane), 0);
    const [marker] = markers;
    for (let i = 0; i < 60; i++) advance(1000 / 60);
    assert.ok(Math.abs(east(marker) - 100) < 1, east(marker));
    // the next report says it is 30 m behind the glide (it slowed, or the timing differed)
    ADSB.render(data({ ...plane, lon: 70 / 111195 }), 1000);
    assert.ok(Math.abs(east(marker) - 100) < 1, east(marker));      // no jump back
    let last = east(marker), step = 0;
    for (let i = 0; i < 60; i++) {
        advance(1000 / 60);
        step = Math.max(step, Math.abs(east(marker) - last));
        last = east(marker);
    }
    assert.ok(Math.abs(east(marker) - 170) < 1, east(marker));      // on the new glide after 1 s
    assert.ok(step < 3, step);   // at most 3 m a frame (100 m/s is 1.7 m a frame): no visible jump

    // polls with the same report (4 a second) do not restart anything
    const report = { ...plane, lon: 70 / 111195 };
    ADSB.render(data({ ...report, age_ms: 1000 }), 2000);
    assert.ok(Math.abs(east(marker) - 170) < 1, east(marker));

    // smoothing_ms = 0: the old way, straight to the new report
    ADSB.render(data({ ...plane, lon: 100 / 111195 }, { smoothing_ms: "0" }), 2000);
    assert.ok(Math.abs(east(marker) - 100) < 1, east(marker));
});

test("a correction of more than a kilometre is a real jump: no blending", () => {
    const { ADSB, markers, advance } = setup();
    const plane = { id: "a1", lat: 0, lon: 0, altitude_m: 300, track: 90, speed_mps: 100, age_ms: 0,
                    quality: "fresh", stale_in_ms: 8000, expire_in_ms: 15000 };
    const data = p => ({ source: "adsb.fi", active: true, status: "connected", center: [0, 0],
                         settings: {}, aircraft: [p] });
    ADSB.render(data(plane), 0);
    const [marker] = markers;
    advance(500);
    ADSB.render(data({ ...plane, lon: 0.03 }), 500);   // 3.3 km away
    assert.ok(Math.abs(marker.getLatLng().lng - 0.03) < 1e-6, marker.getLatLng().lng);
});

test("the status box says why a network refuses and how adsb.lol is paced", () => {
    const { ADSB, status } = setup();
    ADSB.render({
        source: "adsb.fi + airplanes.live + adsb.lol", live: true, active: true, status: "connected",
        center: [-34.56, -58.42], airport: { code: "SABE", name: "Aeroparque" },
        settings: { display_radius_km: "100", show_connection_status: "yes" },
        sources: { "adsb.fi": "connected", "airplanes.live": "refused", "adsb.lol": "rate_limited" },
        answer_ms: { "adsb.fi": 300 },
        source_notes: { "airplanes.live": "only answers feeders' IPs, see airplanes.live/get-started",
                        "adsb.lol": "500 requests a day used up, next try in 83 min; a free key raises it" },
        aircraft: []
    });
    assert.match(status.title, /airplanes.live: refused \(403\) \(only answers feeders' IPs/);
    assert.match(status.title, /adsb.lol: limiting requests \(500 requests a day used up, next try in 83 min/);
});

test("stopping the gliding clears its screen frame, not a timer with the same number", () => {
    const { ADSB, cleared } = setup({ frames: true });
    const plane = { id: "a1", lat: 0, lon: 0, altitude_m: 300, track: 90, speed_mps: 100, age_ms: 0,
                    quality: "fresh", stale_in_ms: 8000, expire_in_ms: 15000 };
    const data = { source: "adsb.fi", active: true, status: "connected", center: [0, 0], settings: {}, aircraft: [plane] };
    ADSB.render(data, 0);   // gliding: screen frame 1001
    ADSB.render(data, 10);  // stopped and started again
    assert.deepEqual(cleared.filter(x => typeof x === "number"), []);
});
