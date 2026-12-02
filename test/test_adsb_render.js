const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

test("demo markers update only on change, dim when stale and disappear on expiry", () => {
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
    for (const file of ["adsb_icons.js", "adsb.js"]) {
        vm.runInNewContext(fs.readFileSync(path.join(__dirname, "..", "static", file), "utf8"),
                           { window, L });
    }
    const { ADSB } = window;
    let fitted;
    ADSB.init({ fitBounds(bounds) { fitted = bounds; } });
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
    assert.equal(fitted, undefined);
    assert.equal(button.hidden, false);
    button.onclick();
    assert.deepEqual(fitted, {center: [60, 25], meters: 20000});
});
