// The radio obstacle list: one building = one obstacle, every building that ruins the link is in it, and
// the chosen one stays chosen (node --test test/test_radio_obstacles.js).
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
const KY = 110574, LAT = -34.6, LON = -58.44, KX = 111320 * Math.cos(LAT * Math.PI / 180);
const at = (x, y) => ({ lat: LAT + y / KY, lon: LON + x / KX });

// marks: one per route sample (2 m apart), {x, y, H, db} or null; answers: what the server says about a mark
function page(marks, answer) {
    const asked = [];
    const ctx = vm.createContext({ Math, Map, Set, Object, Array, JSON, Infinity, Promise,
        map: { distance: (a, b) => Math.hypot((a[0] - b[0]) * KY, (a[1] - b[1]) * KX) }, $: () => ({ selectedIndex: 0 }),
        request: async (url, o) => {
            const points = JSON.parse(o.body).points; asked.push(points.length);
            const r = { points: [], shapes: [] };
            points.forEach(p => {
                const s = answer && answer((p[1] - LON) * KX, (p[0] - LAT) * KY);
                if (!s) { r.points.push(null); return; }
                let k = r.shapes.findIndex(q => q.top === s.top);
                if (k < 0) { k = r.shapes.length; const c = at(s.x, s.y); r.shapes.push({ top: s.top, parts: s.parts, at: [c.lat, c.lon], outline: [] }); }
                r.points.push([s.seed, k]);
            });
            return r;
        } });
    vm.runInContext("const HOME_AGL = 2, IGNORE_M = 10, WEAK_DB = 10; const RADIOS = [{}], source = () => 'city'; let peaks = [], M, LOS = { prof: {}, rays: [] }, marks, drawn = 0;\n"
        + part("function rayGeom(", "// click a radio obstacle") + part("let obSel = null, chosenOb", "function obStretches(")
        + `\nmainEdge = function (a) { return marks[a.ray]; };
        const lk = () => marks.map((m, j) => ({ ray: j, st: m ? m.st ?? 2 : 0, m: m ? -m.db : 20, floor: () => 120 }));
        function render() { drawn++; radioObstacles(0, lk()); }
        this.out = { set(m) { marks = m; M = { homePt: { lat: ${LAT}, lon: ${LON} }, pts: m.map((_, j) => ({ d: 2 * j, link: 0, plan: 60, lat: ${LAT} + (2000 + j) / ${KY}, lon: ${LON} })) }; render(); },
                     get peaks() { return peaks; }, get M() { return M; }, get drawn() { return drawn; }, get obSel() { return obSel; }, choose(k) { obSel = k; } };`, ctx);
    const place = l => l.map(m => m && { ...m, ...at(m.x, m.y) });
    ctx.out.set(place(marks));
    return { p: ctx.out, asked, place, settle: () => new Promise(r => setImmediate(r)) };
}
const GAP = Array(25).fill(null);   // 50 m of good route: what comes after it is another stretch
const run = (n, m) => Array.from({ length: n }, () => m && { ...m });
const tower = (x, y) => Math.hypot(x, y) < 30 ? { top: 7, seed: x < 0 ? 8 : 9, parts: [7, 8, 9], x: 0, y: 0 } : null;

test("two marks on one tower, 45 m apart, are one obstacle", async () => {
    const marks = [...run(15, { x: -22, y: 0, H: 80, db: 24 }), ...run(25, { x: 23, y: 0, H: 70, db: 22 }), null];
    const { p, settle, asked } = page(marks, tower);
    assert.equal(p.peaks.length, 0);   // not before the answer is here: two marks over 30 m apart
    await settle();
    assert.equal(p.peaks.length, 1);
    const [o] = p.peaks;
    assert.equal(Math.round(o.len), 79);   // 40 samples, the first one counts half
     assert.equal(Math.round(o.db), 24);
    assert.ok(Math.abs(o.lon - LON) * KX < 0.1);   // the mark is in the middle of the building
    assert.ok(p.M.pts.slice(0, 40).every(q => q.obk === 0));
    assert.equal(p.M.pts[40].obk, undefined);
    assert.deepEqual(asked, [2]);   // each mark once, and not again
});

test("the list is as long as it has to be", async () => {
    for (const n of [0, 1, 2, 3, 8, 40]) {
        const marks = [null]; for (let k = 0; k < n; k++) marks.push(...run(40 - k % 7, { x: 100 * k, y: 0, H: 60, db: 10 + k }), ...GAP);
        const { p, settle } = page(marks, null); await settle();
        assert.equal(p.peaks.length, n);
        assert.ok(p.peaks.every((o, k) => !k || o.len <= p.peaks[k - 1].len));   // the worst first
        marks.forEach((m, j) => { if (m) assert.ok(Math.abs((p.peaks[p.M.pts[j].obk].lon - LON) * KX - m.x) < 0.1); });
    }
});

test("buildings whose parts follow each other without a break are one obstacle", async () => {
    const A = { x: 0, y: 0, H: 60, db: 20 }, B = { x: 100, y: 0, H: 50, db: 30, st: 1 }, C = { x: 200, y: 0, H: 40, db: 15 };
    const { p, settle } = page([...run(30, A), ...run(60, B), ...GAP, ...run(40, C), null], null); await settle();
    assert.equal(p.peaks.length, 2);
    const [o, c] = p.peaks;
    assert.deepEqual(Array.from(o.parts, g => Math.round((g.lon - LON) * KX)), [100, 0]);   // the one with the most route first
    assert.equal(o.len, 179); assert.equal(o.lost, 59); assert.equal(o.db, 30); assert.equal(c.parts.length, 1);
    assert.deepEqual(JSON.parse(JSON.stringify([o.weakRuns, o.lostRuns])), [[[0, 178]], [[0, 58]]]);   // one bar, not two
    const at = j => [p.M.pts[j].obk, p.M.pts[j].tower === o.parts[0], p.M.pts[j].tower === o.parts[1]];
    assert.deepEqual([at(5), at(40), at(120)], [[0, false, true], [0, true, false], [1, false, false]]);
});

test("a short break is still the same stretch, and a building with two parts joins what it touches", async () => {
    const A = { x: 0, y: 0, H: 60, db: 20 }, B = { x: 100, y: 0, H: 50, db: 22 }, C = { x: 200, y: 0, H: 40, db: 15 };
    for (const [n, there] of [[10, 1], [19, 1], [20, 2]]) {   // up to 40 m, as in the bars of the list
        const { p, settle } = page([...run(30, A), ...Array(n).fill(null), ...run(30, B)], null); await settle();
        assert.equal(p.peaks.length, there, `${n} samples`);
    }
    const { p, settle } = page([...run(30, A), ...run(20, B), ...GAP, ...run(40, C), ...run(20, B)], null); await settle();
    assert.equal(p.peaks.length, 1);
    assert.equal(p.peaks[0].parts.length, 3); assert.equal(p.peaks[0].weakRuns.length, 2);
});

test("without building data: marks within 30 m are one obstacle, as before", async () => {
    const { p, settle, asked } = page([...run(20, { x: 0, y: 0, H: 50, db: 20 }), ...run(20, { x: 25, y: 0, H: 50, db: 15 }), ...GAP, ...run(20, { x: 60, y: 0, H: 50, db: 12 })], null);
    await settle();
    assert.equal(p.peaks.length, 2); assert.equal(p.drawn, 2); assert.deepEqual(asked, [3]);   // asked once
});

test("a building that only weakens the good part of the route is not in the list", async () => {
    const { p, settle } = page([...run(5, { x: 0, y: 0, H: 50, db: 3, st: 0 }), ...run(5, { x: 200, y: 0, H: 50, db: 12, st: 1 })], null);
    await settle();
    assert.equal(p.peaks.length, 1); assert.equal(p.peaks[0].lost, 0);
});

test("a building is in the list when it blocks more than 5 m of the route", async () => {
    const far = { x: 0, y: 0, H: 60, db: 20 }, gap = run(40, null);   // samples every 2 m
    for (const [n, there] of [[1, 0], [2, 0], [3, 1], [4, 1]]) {
        const { p, settle } = page([...gap, ...run(n, { ...far, x: 400 }), ...gap, ...run(30, far), null], null); await settle();
        assert.equal(p.peaks.length, 1 + there, `${2 * n} m`);
        assert.equal(p.M.pts[40].obk, there ? 1 : undefined);      // what is left out has no number on the route either
        assert.equal(p.M.pts[80 + n].obk, 0);
    }
});

test("the chosen building stays chosen when its number changes, and is dropped when it is gone", async () => {
    const A = n => run(2 * n, { x: 0, y: 0, H: 60, db: 20 }), B = n => run(2 * n, { x: 300, y: 0, H: 60, db: 20 });
    const { p, place, settle } = page([...A(20), ...GAP, ...B(10)], null); await settle();
    p.choose(0);
    p.set(place([...A(10), ...GAP, ...B(20)])); assert.equal(p.obSel, 1);
    p.set(place([...A(30), ...GAP, ...B(20)])); assert.equal(p.obSel, 0);
    p.set(place([...A(10), ...B(20)])); assert.equal(p.obSel, 0);                   // now one with the other
    p.set(place([...A(20), ...GAP, ...B(10)])); assert.equal(p.obSel, 1);           // apart again: its biggest building was B
    p.set(place(A(20))); assert.equal(p.obSel, null);
});

// ---- with the real radio maths: a route 2 km away, boxes {x0, x1, y0, y1, h} between it and home
async function flight(boxes, { alt = 60, from = -300, to = 300 } = {}) {
    const pts = [], prof = {}, step = 5;
    for (let y = from; y <= to; y += 2) {
        const j = pts.length, D = Math.hypot(2000, y), n = Math.ceil(D / step), h = new Int16Array(n);
        for (let k = 0; k < n; k++) for (const b of boxes) {
            for (const s of [0, .5, 1]) {   // the box, 15 m wider on both sides, as a check does
                const x = (k + s) * step * 2000 / D, w = x * y / 2000;
                if (x >= b.x0 && x <= b.x1 && w >= b.y0 - 15 && w <= b.y1 + 15) h[k] = Math.max(h[k], b.h * 10);
            }
        }
        pts.push({ ...at(2000, y), d: 2 * j, plan: alt, ground: 0 });
        prof[j] = { h, at: 0, n, step, end: D, top: null, topG: null, incomplete: false };
    }
    const ctx = vm.createContext({ Math, Map, Set, Object, Array, JSON, Infinity, Promise, Float64Array, Int16Array,
        map: { distance: (a, b) => Math.hypot((a[0] - b[0]) * KY, (a[1] - b[1]) * KX) }, $: () => ({ selectedIndex: 0 }),
        request: async (url, o) => {
            const r = { points: [], shapes: boxes.map((b, k) => ({ top: k, parts: [k], at: (c => [c.lat, c.lon])(at((b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2)),
                outline: [[[b.x0, b.y0], [b.x1, b.y0], [b.x1, b.y1], [b.x0, b.y1]].map(p => (c => [c.lat, c.lon])(at(...p)))] })) };
            JSON.parse(o.body).points.forEach(p => {
                const x = (p[1] - LON) * KX, y = (p[0] - LAT) * KY;
                const k = boxes.findIndex(b => x > b.x0 - 6 && x < b.x1 + 6 && y > b.y0 - 17 && y < b.y1 + 17 && Math.abs(b.h - p[2]) < 1);
                r.points.push(k < 0 ? null : [k, k]);
            });
            return r;
        } });
    vm.runInContext("const HOME_AGL = 2, IGNORE_M = 10, WEAK_DB = 10; const RADIOS = [{ name: 'r', f: 2440, tx: 20, gt: 2, gr: 2, sens: -108 }], source = () => 'city'; let peaks = [], M, LOS;\n"
        + part("function rayGeom(", "// click a radio obstacle") + part("let obSel = null, chosenOb", "function obStretches(")
        + "\nfunction render() { radioObstacles(0, linkMargins(0)); }\nthis.out = { set(m, l) { M = m; LOS = l; render(); }, get peaks() { return peaks; }, get lk() { return linkMargins(0); } };", ctx);
    ctx.out.set({ homePt: at(0, 0), pts }, { rays: pts.map((_, j) => j), prof: { city: prof } });
    await new Promise(r => setImmediate(r));
    const { peaks, lk } = ctx.out;
    // every weak sample has one building, and each listed one has some
    const weak = lk.filter(a => a.st >= 1).length, got = pts.filter(p => p.obk !== undefined);
    assert.ok(weak - got.length <= 10 * boxes.length, `${weak} weak, ${got.length} with a building`);
    peaks.forEach((o, k) => o.parts.forEach(g => assert.ok(got.some(p => p.obk === k && p.tower === g))));
    return Array.from(peaks, o => Array.from(o.parts, g => g.shape.top)).flat();
}
const wide = { x0: 1000, x1: 1020, y0: -60, y1: 60, h: 100 }, behind = { x0: 1500, x1: 1520, y0: -50, y1: 50, h: 100 };

test("two towers behind each other block the same part: only the one that blocks more of it", async () => {
    assert.deepEqual(await flight([wide]), [0]);
    assert.deepEqual(await flight([behind]), [0]);
    assert.deepEqual(await flight([wide, behind]), [0]);
    assert.deepEqual(await flight([behind, wide]), [1]);
});

test("a tower with a part of its own is in the list too", async () => {
    assert.deepEqual((await flight([wide, behind, { x0: 1500, x1: 1520, y0: 130, y1: 190, h: 100 }])).sort(), [0, 2]);
});

test("a low building that weakens the link does not hide the tower that cuts it", async () => {
    const low = { x0: 300, x1: 320, y0: -60, y1: 60, h: 22 };   // weak at most, on a wider part
    assert.deepEqual(await flight([low]), [0]);
    const both = await flight([low, { ...behind, h: 160 }]);
    assert.ok(both.includes(1), String(both));
});

test("a building that two others cover together is not in the list", async () => {
    // the middle one blocks the most, the two others all of it between them, and more beside it
    const mid = { x0: 1000, x1: 1020, y0: -50, y1: 50, h: 100 }, l = { x0: 1500, x1: 1520, y0: -140, y1: 5, h: 100 }, r = { ...l, y0: -5, y1: 140 };
    assert.deepEqual((await flight([mid, l, r])).sort(), [1, 2]);
    const wideMid = { x0: 600, x1: 620, y0: -45, y1: 45, h: 100 };   // 1.5 times as wide a shadow: taken first, then not needed
    assert.deepEqual((await flight([wideMid, { ...l, y0: -160 }, { ...r, y1: 160 }])).sort(), [1, 2]);
});

test("a few metres beside a blocked part are the same part", async () => {
    const { p, settle } = page([...run(50, { x: 0, y: 0, H: 50, db: 20 }), ...run(6, { x: 100, y: 0, H: 50, db: 15 })], null); await settle();
    assert.equal(p.peaks.length, 1); assert.equal(p.M.pts[52].obk, undefined);
    const alone = page([...run(50, { x: 0, y: 0, H: 50, db: 20 }), ...Array(40).fill(null), ...run(6, { x: 100, y: 0, H: 50, db: 15 })], null); await alone.settle();
    assert.equal(alone.p.peaks.length, 2);   // the same few metres on their own: listed
});

test("the fans of an obstacle all turn the same way, a leg flown back too", () => {
    const ctx = vm.createContext({ Math });
    vm.runInContext(part("function fanOf(", "function shapeOutline(") + "\nthis.fan = fanOf;", ctx);
    const area = ring => ring.reduce((t, [y, x], i) => { const [v, u] = ring[(i + 1) % ring.length]; return t + x * v - u * y; }, 0) / 2;
    const out = [], back = [];
    for (let k = 0; k <= 10; k++) { out.push([10, k]); back.unshift([12, k]); }
    const f = Array.from(ctx.fan([0, 0], [...out, ...back]), r => Array.from(r[0], p => Array.from(p)));
    assert.equal(f.length, 2);
    assert.ok(f.every(r => area(r) > 0));
    assert.deepEqual(f.map(r => Math.round(area(r))), [50, 70]);   // both whole triangles (and the way between the legs), no hole between the two legs
    assert.equal(ctx.fan([0, 0], [[1, 1], [2, 2], [3, 3]]).length, 1);   // straight away from it
    assert.equal(ctx.fan([0, 0], [[1, 1]]).length, 1);
});
