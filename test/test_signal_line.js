// The radio link on the route line of the map: whole, dashes with growing gaps, dots (signalLegs(), signalMarks()).
// Never better than it is: node --test test/test_signal_line.js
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
const ctx = vm.createContext({ Math, Map, Array, Float32Array, Float64Array, Uint8Array });
vm.runInContext("const WEAK_DB = 10, ROUTE_EVERY = 100; let M, LOS;\n" + part("const DASH = 14", "const SignalLine =")
    + "\nthis.out = { signalLegs, signalMarks, weakness, DASH, GAP_MIN, GAP_MAX, DOT_EVERY, set(m, l = {}) { M = m; LOS = l; } };", ctx);
const { signalLegs, signalMarks, weakness, DASH, GAP_MIN, GAP_MAX, DOT_EVERY, set } = ctx.out;
const random = seed => () => (seed = (seed * 16807) % 2147483647) / 2147483647;

// wps: place along one line; sample(leg, t): {link, st}
function route(wps, sample, n = 50) {
    const pts = [];
    for (let leg = 0; leg + 1 < wps.length; leg++) for (let k = leg ? 1 : 0; k <= n; k++) {
        const t = k / n, s = sample(leg, t), link = s.link;
        pts.push({ leg, t, lat: wps[leg] + (wps[leg + 1] - wps[leg]) * t, lon: 0, link, lst: link === null ? null : link < 0 ? 2 : link < 10 ? 1 : 0, st: s.st || 0 });
    }
    return { pts, wps: wps.map(lat => ({ lat, lon: 0 })) };
}
const along = (leg, px) => leg.at.map(a => px * (a - leg.at[0]) / (leg.at[leg.at.length - 1] - leg.at[0]));

test("full signal is a whole line, weaker has wider gaps, lost is a row of fine dots", () => {
    const marks = link => { set(route([0, 1], () => ({ link }))); const [leg] = signalLegs(); return signalMarks(leg, along(leg, 600)); };
    assert.deepEqual(Array.from(marks(25), m => ({ ...m })), [{ s: 0, e: 600, s0: 0, s1: 600, st: 0, dot: 0 }]);
    assert.equal(marks(10).length, 1);
    let before = 0;
    for (const link of [9.9, 7, 5, 2, 0]) {
        const m = marks(link), gap = m[1].s0 - m[0].s1;
        assert.ok(Math.abs(m[0].s1 - m[0].s0 - DASH) < 1e-9 && gap > before && gap >= GAP_MIN && gap <= GAP_MAX + 1e-6, `${link} dB: ${gap}`);
        assert.ok(m.every(x => !x.dot) && Math.abs(m[0].s0 - gap / 2) < 1e-6); before = gap;   // half a gap first
    }
    const lost = marks(-3);
    assert.equal(lost.length, 1); assert.equal(lost[0].dot, Math.round(600 / DOT_EVERY)); assert.equal(lost[0].s1, 600);   // all of it in one
    assert.ok(DOT_EVERY < DASH / 3 && DOT_EVERY < GAP_MIN);   // nothing like the dashes
});

test("no line of sight yet: whole; missing terrain: never as a good link", () => {
    const m = route([0, 1], () => ({ link: null }));
    set(m, null); assert.equal(weakness(m.pts[0]), 0);
    set(m); const [leg] = signalLegs(), marks = signalMarks(leg, along(leg, 600));
    assert.ok(Math.abs(marks[1].s0 - marks[0].s1 - GAP_MAX) < 1e-6 && marks.length > 15);
});

test("at every zoom: no part missing, no lost, weak or low part hidden", () => {
    const rnd = random(3);
    for (let n = 0; n < 400; n++) {
        const link = Array.from({ length: 301 }, () => 0), st = [];
        for (let k = 0; k <= 300;) { const to = k + 1 + Math.floor(60 * rnd() ** 3), v = [20, 20, 6, 1, -4, null][Math.floor(6 * rnd())], c = rnd() < .15 ? 1 + Math.floor(2 * rnd()) : 0; for (; k < to && k <= 300; k++) { link[k] = v; st[k] = c; } }
        set(route([0, 1], (_, t) => ({ link: link[Math.round(t * 300)], st: st[Math.round(t * 300)] }), 300));
        const [leg] = signalLegs(), px = [3, 40, 200, 900, 6000][n % 5], marks = signalMarks(leg, along(leg, px));
        let s = 0;
        for (const m of marks) { assert.ok(Math.abs(m.s - s) < 1e-6 && m.e > m.s && m.s0 >= m.s && m.s1 > m.s0 && m.s1 <= m.e + 1e-9, `${n}`); s = m.e;
            if (m.dot) assert.ok((m.e - m.s) / m.dot < DOT_EVERY * 1.51 && (m.dot === 1 || (m.e - m.s) / m.dot > DOT_EVERY / 1.51), `${n}: dots of ${m.e - m.s}`); }
        assert.ok(Math.abs(s - px) < 1e-6);
        link.forEach((v, k) => {
            const x = px * k / 300, m = marks.find(q => x >= q.s - 1e-6 && x <= q.e + 1e-6), around = marks.filter(q => x >= q.s - .51 * px / 300 - 1e-6 && x <= q.e + .51 * px / 300 + 1e-6);
            assert.ok(m);
            if (v !== null && v < 0) assert.ok(around.some(q => q.dot), `${n}: lost at ${x}`);
            if (v === null || v < 10) assert.ok(around.some(q => q.dot || q.e > q.s1 || q.e - q.s <= DASH + 1e-6), `${n}: weak at ${x}`);
            assert.ok(around.some(q => q.st >= st[k]), `${n}: colour at ${x}`);
        });
    }
});

test("weak starts and ends with a gap: where the grey line of the graph crosses the route", () => {
    set(route([0, 1], (_, t) => ({ link: t > .3 && t < .7 ? 9 : 20 }), 1000));
    const [leg] = signalLegs(), marks = signalMarks(leg, along(leg, 1000)), whole = marks.filter(m => m.e - m.s > 100);
    assert.equal(whole.length, 2);
    assert.ok(Math.abs(whole[0].s1 - 300) < 2);
    const next = marks[marks.indexOf(whole[0]) + 1], last = marks[marks.indexOf(whole[1]) - 1];
    assert.ok(next.s0 - whole[0].s1 >= GAP_MIN / 2 && whole[1].s0 - last.s1 >= GAP_MIN / 2);
});

test("there and back on the same line: one line, with the worse signal of both", () => {
    set(route([0, 1, 0, 2], (leg, t) => ({ link: leg === 0 && t > .8 ? 4 : leg === 1 && t > .7 ? -2 : 30, st: leg === 1 && t < .1 ? 2 : 0 })));
    const legs = signalLegs();
    assert.equal(legs.length, 2);   // 0-1 and 0-2
    const marks = signalMarks(legs[0], along(legs[0], 1000)), at = x => marks.find(m => x >= m.s && x < m.e);
    assert.ok(at(100).dot > 1); assert.equal(at(500).dot, 0); assert.equal(at(500).s1, at(500).e);
    assert.ok(at(900).e > at(900).s1); assert.equal(at(985).st, 2);
    assert.equal(signalMarks(legs[1], along(legs[1], 1000)).length, 1);
});

test("the graph has every leg by itself, with the same signs as the map", () => {
    set(route([0, 1, 0], (leg, t) => ({ link: leg === 1 && t > .5 ? -2 : 30, st: leg === 0 && t > .8 ? 2 : 0 })));
    const legs = signalLegs(false), signs = leg => signalMarks(leg, along(leg, 1000));
    assert.equal(legs.length, 2);
    assert.ok(signs(legs[0]).every(m => !m.dot && m.e === m.s1)); assert.equal(signs(legs[0]).at(-1).st, 2);
    assert.ok(signs(legs[1]).some(m => m.dot)); assert.ok(signs(legs[1]).every(m => m.st === 0));
    for (const leg of legs) assert.equal(leg.of.length, leg.line.length);
    assert.deepEqual([legs[0].of[0], legs[0].of.at(-1), legs[1].of[0], legs[1].of.at(-1)], [0, 50, 50, 100]);   // from the waypoint on
});

test("an obstacle's number never covers a part that is too close to a building or would hit one", () => {
    const box = vm.createContext({ Math });
    vm.runInContext("let M, peaks; " + part("const PEAK_CLEAR = 13;", "map.on('zoomend', () => { if (M?.clear)").replace(/const peakIcon = .*\n/, "")
        + "\nthis.shift = (m, p, g, z) => { M = m; peaks = p; return peakShift(g, z); };", box);
    const metre = 1 / 111320, g = { lat: 0, lon: 0 }, px = z => 156543.034 / 2 ** z;
    const M = st => ({ clear: {}, pts: Array.from({ length: 401 }, (_, k) => ({ lat: 4 * metre, lon: (k - 200) * 2 * metre, st })) });
    const shift = (st, z, others = []) => Array.from(box.shift(M(st), [{ parts: [g, ...others] }], g, z));
    assert.deepEqual(shift(0, 14), [0, 0]);            // nothing wrong there: on its building
    assert.deepEqual(shift(2, 20), [0, 0]);            // far enough from the line at this zoom
    for (const st of [1, 2]) for (const z of [13, 14, 15.5, 17]) {
        const [x, y] = shift(st, z), line = -4 / px(z);
        assert.ok(Math.abs(y - line) >= 12.4, `${z}: ${x}, ${y}`); assert.ok(Math.hypot(x, y) < 27);
    }
    const [x, y] = shift(2, 14), other = { lat: -y * px(14) * metre, lon: x * px(14) * metre };
    const [x2, y2] = shift(2, 14, [other]);            // nor on another number, where there is room
    assert.ok(Math.hypot(x2 - x, y2 - y) >= 19);
});
