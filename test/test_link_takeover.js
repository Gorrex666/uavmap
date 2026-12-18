// After a waypoint edit the page takes over the radio numbers (Link) of a ray of the line of sight before
// when the ray is the same: same end, plan, ground and heights. They must be the numbers of working it out
// again, the floors too, also when a ray is taken over twice (node --test test/test_link_takeover.js).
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
const ctx = vm.createContext({ Math, Map, Object, Array, Float64Array, Int32Array, Infinity, NaN });
vm.runInContext("const HOME_AGL = 2, IGNORE_M = 10, WEAK_DB = 10; let M, LOS; const source = () => 'city';\n"
    + "const RADIOS = [{ name: '2.4G', f: 2440, tx: 20, gt: 2, gr: 2, sens: -108 }, { name: '915M', f: 915, tx: 24, gt: 2, gr: 2, sens: -112 }];\n"
    + "let radio = 0; const $ = () => ({ selectedIndex: radio });\n"
    + part("function rayGeom(", "// ---- radio obstacles (list at the top left")
    + "\nthis.out = { linkMargins, set(m, l) { M = m; LOS = l; }, forget() { lastLinks = null; }, radio(k) { radio = k; } };", ctx);
const page = ctx.out;
const random = seed => () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const LAT = -34.6, LON = -58.44, KY = 110574, KX = 111320 * Math.cos(LAT * Math.PI / 180), HOME = { lat: LAT, lon: LON };
const STEP = 5;

// a ray's heights (dm, every STEP m) to a place x, y m from home: flat ground, some buildings, now and then no data
function heights(rnd, D) {
    const n = Math.ceil(D / STEP), h = new Int32Array(n);
    for (let k = 0; k < n; k++) h[k] = rnd() < 0.0003 ? -32768 : 200 + (rnd() < 0.08 ? Math.round(700 * rnd() ** 2) : 0);
    return h;
}
const prof = (h, D, at = 0, buf = null) => {   // in a bigger buffer at `at`, as the line of sight file gives them
    const b = buf || new Int32Array(at + h.length);
    b.set(h, at);
    return { h: b, at, n: h.length, step: STEP, end: D, top: null, topG: null, incomplete: false };
};
// a route sample of the first check: its place, plan, ground and heights
function samples(rnd, count) {
    return Array.from({ length: count }, (_, j) => {
        const x = 800 + 3 * j, y = 1500 + 400 * Math.sin(j / 40), D = Math.hypot(x, y);
        return { lat: LAT + y / KY, lon: LON + x / KX, plan: 45 + Math.round(30 * rnd()), ground: 20 + Math.round(5 * rnd()), h: heights(rnd, D) };
    });
}
// a check and its line of sight from samples (copies: every check has its own arrays)
function check(list, everyOther = false) {
    const pts = list.map((s, j) => ({ lat: s.lat, lon: s.lon, plan: s.plan, ground: s.ground, d: 2 * j }));
    const rays = pts.map((_, j) => j).filter(j => !everyOther || j % 2 === 0 || j === pts.length - 1);
    const city = {};
    rays.forEach(j => {
        const s = list[j], D = Math.max(Math.hypot((s.lon - LON) * KX, (s.lat - LAT) * KY), 1);
        city[j] = prof(Int32Array.from(s.h), Math.round(D * 10) / 10, s.at || 0);
    });
    return [{ homePt: HOME, pts }, { rays, prof: { city } }];
}
const numbers = a => [a.ray, a.m, a.st, a.edge, a.H, a.v, a.D, a.A, a.plan];
// the floors as the page asks for them: with a bar (the highest so far), then all of them
function floors(lk, rnd, all = true) {
    const out = [];
    let low = -Infinity, high = -Infinity;
    lk.forEach(a => {
        if (rnd() < 0.5) { low = Math.max(low, a.floor(0, low) ?? Infinity); high = Math.max(high, a.floor(10, high) ?? Infinity); }
        out.push(low, high);
    });
    if (all) lk.forEach(a => out.push(a.lostBelow, a.fullFrom));
    return out;
}
// the page after an edit, with the links of the check before (made with `before`) and without them
function both(first, edited, before, homes = [20, 20]) {
    page.forget();
    page.set(...first);
    const old = page.linkMargins(homes[0]);
    before(old);
    page.set(...edited);
    const taken = page.linkMargins(homes[1]);
    page.forget();
    page.set(...check2(edited));
    const fresh = page.linkMargins(homes[1]);
    return { old, taken, fresh };
}
const check2 = ([m, l]) => {   // the same check as new objects: nothing kept
    const city = {};
    Object.entries(l.prof.city).forEach(([j, P]) => { city[j] = { ...P, h: Int32Array.from(P.h), top: null, topG: null, incomplete: false }; });
    return [{ homePt: m.homePt, pts: m.pts.map(p => ({ ...p })) }, { rays: [...l.rays], prof: { city } }];
};
function same(taken, fresh, seed) {
    assert.equal(taken.length, fresh.length);
    taken.forEach((a, j) => assert.deepEqual(numbers(a), numbers(fresh[j]), `sample ${j}`));
    assert.deepEqual(floors(taken, random(seed)), floors(fresh, random(seed)));
}

test("a ray taken over from the check before gives the numbers of working it out again", () => {
    const rnd = random(11), list = samples(rnd, 400);
    // the edit: 30 new samples before, the others moved along; some of them changed
    const fresh = samples(random(99), 30);
    const changed = list.map((s, j) => {
        const t = { ...s };
        if (j % 7 === 0) t.plan += 3;                                                  // another altitude there
        if (j % 11 === 0) t.ground += 1;                                               // another ground
        if (j % 13 === 0) { t.h = Int32Array.from(s.h); t.h[j % 2 ? t.h.length - 1 : t.h.length >> 1] += 150; }   // another building (or the last step)
        if (j % 17 === 0) t.at = 37;                                                   // the same heights elsewhere in the file
        return t;
    });
    for (const everyOther of [false, true]) {
        const { old, taken, fresh: want } = both(check(list, everyOther), check([...fresh, ...changed], everyOther),
            old => floors(old, random(5), false));   // the old links have worked out some floors: those are taken over too
        same(taken, want, 3);
        // taken over: the unchanged rays (their floors are the old ones), and only those
        const olds = new Set(old.map(a => a.lost).filter(Boolean));
        let kept = 0;
        taken.forEach((a, j) => {
            const k = j - 30, shared = olds.has(a.lost);
            if (a.ray !== j) return;   // between two rays: the worse one
            if (shared) kept++;
            if (k < 0 || k % 7 === 0 || k % 11 === 0 || k % 13 === 0) assert.ok(!shared, `sample ${j} was changed`);
            else assert.ok(shared || !old[k].lost, `sample ${j} is the same`);
        });
        assert.ok(kept > (everyOther ? 50 : 100), `${kept} taken over`);
    }
});

test("taken over twice, and not for another home height or radio", () => {
    const rnd = random(23), list = samples(rnd, 300);
    const a = check(list), b = check([...samples(random(7), 10), ...list]), c = check([...list.slice(50), ...samples(random(8), 5)]);
    page.forget();
    page.set(...a); floors(page.linkMargins(20), random(1), false);
    page.set(...b); const first = page.linkMargins(20); floors(first, random(2));
    page.set(...c); const twice = page.linkMargins(20);
    page.forget();
    const c2 = check2(c); page.set(...c2);
    same(twice, page.linkMargins(20), 4);
    assert.ok(twice.some(x => first.some(y => y.lost && y.lost === x.lost)));
    // another home height: nothing is taken over
    const h = both(a, b, old => floors(old, random(5)), [20, 25]);
    same(h.taken, h.fresh, 6);
    const olds = new Set(h.old.map(x => x.lost).filter(Boolean));
    assert.ok(!h.taken.some(x => olds.has(x.lost)));
    // another radio
    page.forget(); page.set(...a); floors(page.linkMargins(20), random(5));
    page.radio(1); page.set(...b);
    const other = page.linkMargins(20);
    page.forget(); page.set(...check2(b));
    same(other, page.linkMargins(20), 7);
    page.radio(0);
});
