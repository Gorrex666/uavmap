// A route check as bytes (route_file.py) and what the page makes of it: samples, the route line with few points,
// the place of the UAV, the radio lines (node --test test/test_check_file.js).
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const app = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
const part = (from, to) => {
    assert.ok(app.includes(from) && app.indexOf(to) > app.indexOf(from), `${from} ... ${to}`);
    return app.slice(app.indexOf(from), app.indexOf(to));
};
const random = seed => () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const ctx = vm.createContext({ ArrayBuffer, DataView, TextDecoder, Float64Array, Int32Array, Int16Array, Uint8Array, Math, Map, Object, Array, JSON, Infinity, NaN, Error });
vm.runInContext("const HOME_AGL = 2, IGNORE_M = 10, WEAK_DB = 10, GRAPH_NEAR_M = 60; let M, LOS, uav, uavCourse = 0; const source = () => 'city';\n"
    + "const $ = () => ({ value: '10' }), TelemetryPanel = { age: () => 0 }, problem = () => null, noteCourse = () => {};\n"
    + part("// Each sample stands for the route", "// ---- the radio link on the route line") + part("function rayGeom(", "// The radio numbers of one ray only change")
    + part("// distance (m) from a position", "const SRC_NAME =") + part("// bearing of the route at a sample", "// ---- next waypoint (card under")
    + part("let located = null", "// the drone icon on the map: cheap") + part("// For the radio lines: the highest", "function drawWalls(")
    + part("// A route check: its samples", "// A line of sight as the app keeps it")
    + "\nthis.out = { checkFile, routeLine, halfway, floorBins, locate, project, Link, stepProf, set(m, l) { M = m; LOS = l; located = null; }, fly(u, c) { uav = u; uavCourse = c; located = null; return locate(); } };", ctx);
const { checkFile, routeLine, halfway, floorBins, Link, stepProf, set, fly } = ctx.out;

const NAMES = ["t", "d", "lat", "lon", "ob", "ground", "ob_line", "city_h", "suspect"];
function bytes(rows, head = {}) {
    let text = Buffer.from(JSON.stringify({ ...head, points: rows.length }));
    text = Buffer.concat([text, Buffer.alloc((8 - (4 + text.length) % 8) % 8, " ")]);
    const size = Buffer.alloc(4); size.writeUInt32LE(text.length);
    const raw = a => Buffer.from(a.buffer, a.byteOffset, a.byteLength);
    const all = Buffer.concat([size, text, ...NAMES.map(k => raw(Float64Array.from(rows, p => p[k] ?? NaN))),
        raw(Int32Array.from(rows, p => p.leg)), Buffer.from(rows.map(p => p.cov))]);
    return all.buffer.slice(all.byteOffset, all.byteOffset + all.length);
}
// a route of straight legs with a sample every 2 m
function route(wps, step = 2) {
    const rows = [];
    let d = 0;
    for (let i = 0; i + 1 < wps.length; i++) {
        const [a, b] = [wps[i], wps[i + 1]], L = Math.hypot((b[0] - a[0]) * 110574, (b[1] - a[1]) * 91600), n = Math.max(1, Math.ceil(L / step));
        for (let k = i ? 1 : 0; k <= n; k++) rows.push({ leg: i, t: k / n, d: d + L * k / n, lat: a[0] + (b[0] - a[0]) * k / n, lon: a[1] + (b[1] - a[1]) * k / n, cov: 0 });
        d += L;
    }
    return rows;
}

test("the samples come out as they went in, no data as null", () => {
    const rows = [{ leg: 0, t: 0, d: 0, lat: -34.6, lon: -58.4, ob: 12.25, ground: 0, ob_line: null, cov: 2, city_h: 8.5, suspect: null },
                  { leg: 3, t: 1, d: 7.125, lat: -34.61, lon: -58.41, ob: null, ground: null, ob_line: 3, cov: 0, city_h: null, suspect: 300 }];
    for (const n of [0, 1, 2]) {
        const m = checkFile(bytes(rows.slice(0, n), { text: "ñ", total: 7.125 }));
        assert.equal(m.text, "ñ"); assert.equal(m.total, 7.125); assert.equal(m.pts.length, n);
        m.pts.forEach((p, i) => Object.entries(rows[i]).forEach(([k, v]) => assert.equal(p[k], v, k)));
    }
    const b = bytes(rows);
    assert.throws(() => checkFile(b.slice(0, b.byteLength - 1)), /damaged/);
    const old = { pts: [{ obs: 3 }] };
    assert.equal(checkFile(old), old);   // a check of an older version, as text
});

test("the line of the route: few points, never off the samples, stretches without gaps", () => {
    const wps = [[-34.6, -58.4], [-34.62, -58.43], [-34.62, -58.43], [-34.5, -58.43], [-34.5001, -58.4299]], pts = route(wps);
    set({ pts }, null);
    const all = routeLine(0, pts.length - 1);
    assert.ok(all.length < pts.length / 80, `${all.length} of ${pts.length}`);
    wps.forEach(w => assert.ok(all.some(q => q[0] === w[0] && q[1] === w[1])));   // the corners
    const off = (p, a, b) => {
        const x = q => [(q[1] - p.lon) * 91600, (q[0] - p.lat) * 110574], [ax, ay] = x(a), [bx, by] = x(b), dx = bx - ax, dy = by - ay;
        const t = Math.max(0, Math.min(1, -(ax * dx + ay * dy) / (dx * dx + dy * dy || 1)));
        return Math.hypot(ax + t * dx, ay + t * dy);
    };
    for (const p of pts) assert.ok(Math.min(...all.slice(1).map((b, i) => off(p, all[i], b))) < 0.01);
    for (const [i, k, n] of [[0, 4, 5], [5, 5, 6], [6, pts.length - 1, 7]]) {   // the next one starts where it ends
        const line = routeLine(i, k);
        if (k < pts.length - 1) assert.deepEqual([...line[line.length - 1]], [...routeLine(n, n + 1)[0]]);
    }
    set({ pts: [{ lat: 10, lon: 179.9999, t: 0.5 }, { lat: 10, lon: -179.9999, t: 0.5 }, { lat: 10, lon: -179.9997, t: 0.5 }] }, null);
    assert.ok(Math.abs(Math.abs(halfway(0)[1]) - 180) < 1e-9); assert.ok(Math.abs(halfway(1)[1] + 179.9998) < 1e-9);
});

test("the UAV's place on the route: the same as looking at every sample", () => {
    const rnd = random(8), KX = 111320 * Math.cos(-34.6 * Math.PI / 180);
    const wps = [[-34.6, -58.4], [-34.63, -58.45], [-34.6, -58.45], [-34.61, -58.4], [-34.6, -58.4]];
    const pts = route(wps); pts.forEach((p, i) => { p.obs = i % 50; p.plan = 100; });
    const M = { pts, wps: wps.map(([lat, lon]) => ({ lat, lon })), corridor: 20 };
    let on = 0;
    for (let n = 0; n < 300; n++) {
        const at = pts[Math.floor(rnd() * pts.length)], u = { lat: at.lat + (rnd() - .5) * .002 * (n % 3), lon: at.lon + (rnd() - .5) * .002 * (n % 3), alt_asl_m: 100 };
        set(M, null);
        const got = fly(u, 360 * rnd());
        const near = pts.map((p, i) => ({ p, ...ctx.out.project(i, u.lat, u.lon) })).filter(q => q.off <= 20
            && Math.abs(q.p.lat - u.lat) * 110574 < 120 && Math.abs(q.p.lon - u.lon) * KX < 120);
        if (!near.length) { assert.equal(got.onRoute, null); continue; }
        on++;
        assert.ok(got.text.includes(`Clearance ${Math.round(100 - Math.max(...near.map(q => q.p.obs)))} m`), got.text);
    }
    assert.ok(on > 100);
});

test("the radio lines: the highest of the rays that decide each stretch", () => {
    const rnd = random(12), R = { f: 2440, tx: 20, gt: 2, gr: 2, sens: -95 }, pts = route([[-34.6, -58.4], [-34.6, -58.36]], 12), prof = {};
    const homePt = { lat: -34.61, lon: -58.4 };
    pts.forEach((p, j) => {
        p.plan = 60 + 40 * rnd(); p.ground = 5;
        const D = Math.hypot((p.lon - homePt.lon) * 111320 * Math.cos(homePt.lat * Math.PI / 180), (p.lat - homePt.lat) * 110574), n = Math.ceil(D / 5);
        prof[j] = stepProf(Int16Array.from({ length: n }, () => (rnd() < .02 ? 100 + 700 * rnd() : 50)), 0, n, 5, D);
        if (j === 40) prof[j].h.fill(-32768, 10, 60);   // missing terrain
    });
    const rays = pts.map((_, j) => j).filter(j => j % 3 === 0 || j === 40).sort((a, b) => a - b);
    set({ pts, homePt }, { rays, prof: { city: prof } });
    const bin = d => Math.floor(d / 300), fresh = () => rays.forEach(j => { pts[j].radio = new Link(j, 12, R); });
    fresh();
    const want = [new Map(), new Map()], own = new Set(rays);
    pts.forEach((p, j) => { if (!own.has(j)) Object.defineProperty(p, "radio", { get: () => pts[rays.findLast(q => q < j)].radio }); });   // between two rays: one of them
    pts.forEach((_, j) => [pts[j].radio.lostBelow, pts[j].radio.fullFrom].forEach((v, i) => {
        const k = bin(pts[j].d), b = want[i], h = v === undefined ? NaN : v === null ? Infinity : v;
        b.set(k, !b.has(k) || Number.isNaN(h) || h > b.get(k) ? h : b.get(k));
    }));
    fresh();
    const got = floorBins(bin);
    want.forEach((b, i) => { assert.equal(got[i].size, b.size); b.forEach((v, k) => assert.ok(Object.is(got[i].get(k), v), `${i} ${k}: ${got[i].get(k)} ${v}`)); });
    assert.ok([...want[0].values()].some(Number.isNaN));
    for (const { plan, radio } of rays.map(j => pts[j])) {   // a line is above the route exactly where its own signs say so
        if (radio.m === null) continue;
        const lost = (radio.lostBelow ?? Infinity) - plan, weak = (radio.fullFrom ?? Infinity) - plan;
        assert.equal(lost > 0, radio.st === 2);
        assert.equal(weak > 0, radio.st > 0);
    }
    const exact = rays.map(j => [pts[j].radio.lostBelow, pts[j].radio.fullFrom]);   // asked for again: finished, not cut short
    fresh();
    rays.forEach((j, i) => assert.deepEqual([pts[j].radio.lostBelow, pts[j].radio.fullFrom], exact[i]));
});
