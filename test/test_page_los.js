// The page's radio maths on the heights along a ray: the same numbers as looking at every step, and
// every saved line-of-sight format still loads (node --test test/test_page_los.js).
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
const ctx = vm.createContext({ ArrayBuffer, DataView, TextDecoder, Float64Array, Int32Array, Int16Array, Uint8Array, Math, Map, Object, Array, JSON });
vm.runInContext("const HOME_AGL = 2, IGNORE_M = 10, WEAK_DB = 10; let M, LOS; const source = () => 'city';\n"
    + part("function rayGeom(", "// The radio numbers of one ray only change")
    + part("const SOURCES = [", "// the line of sight for the loaded mission, now")
    + "\nconst linkRay = (j, home, R) => new Link(j, home + HOME_AGL, R);\nthis.out = { linkProf, linkRay, unpackLos, EMPTY_PROF, GAP, set(m, l) { M = m; LOS = l; } };", ctx);
const { linkProf, linkRay, unpackLos, EMPTY_PROF, GAP } = ctx.out;
const R = { f: 2440, tx: 20, gt: 2, gr: 2, sens: -108 };
const v3 = (b, h, bin_m = 5) => unpackLos({ v: 3, prof: { city: { 0: [b, h] } }, info: { bin_m } }).prof.city[0];
const random = seed => () => (seed = (seed * 16807) % 2147483647) / 2147483647;
// heights per step, in metres (NaN: no terrain data)
const heights = P => Array.from(P.h.subarray(P.at, P.at + P.n), v => v <= GAP ? NaN : v / 10);

// ---- the reference: every boundary between two steps, the higher of both (the loops up to 0.579)
function J(v) { return v > -0.78 ? 6.9 + 20 * Math.log10(Math.sqrt((v - 0.1) * (v - 0.1) + 1) + v - 0.1) : 0; }
function everyStep(H, step, D, homeEle, R, B) {
    const lam = 299.792458 / R.f, A = homeEle + 2, bulge = x => x * (D - x) / 1.7e7;
    const worst = (dA, hA, dB, hB, ignA, ignB) => {
        let best = { v: -99, x: null, h: null };
        const left = dA + ignA, right = dB - ignB;
        const see = (x, h) => {
            const a = x - dA, b = dB - x, hc = h + bulge(x);
            const v = (hc - hA - (hB - hA) * a / (dB - dA)) * Math.sqrt(2 * (a + b) / (lam * a * b));
            if (v > best.v) best = { v, x, h: hc };
        };
        for (let k = 1; k < H.length; k++) {
            const h = Number.isNaN(H[k]) ? H[k - 1] : Number.isNaN(H[k - 1]) ? H[k] : Math.max(H[k - 1], H[k]);
            if (k * step > left && k * step < right && !Number.isNaN(h)) see(k * step, h);
        }
        if (best.x === null && dA === 0 && dB === D && left < right) {   // all of it inside one step
            const k = Math.floor(left / step);
            if (k < H.length && !Number.isNaN(H[k])) see((left + right) / 2, H[k]);
        }
        return best;
    };
    const e = worst(0, A, D, B, 10, 10);
    let loss = J(e.v);
    if (e.v > -0.78) loss += J(worst(0, A, e.x, e.h, 10, 1).v) + J(worst(e.x, e.h, D, B, 1, 10).v);
    const D3 = Math.sqrt(D * D + (B - A) * (B - A));
    return { m: R.tx + R.gt + R.gr - (D3 < 1 ? 0 : 20 * Math.log10(D3 / 1000) + 20 * Math.log10(R.f) + 32.44) - loss - R.sens,
             edge: e.v > -0.78 ? e.x : null };
}
// a made-up ray in v3 form: long flat stretches or city blocks
function madeUp(rnd, n) {
    const D = Math.round(20 + 9000 * rnd() ** 2) + (n % 3 ? 0 : 0.3), end = Math.round(D * 10), long = rnd() < 0.5 ? 6 : 300;
    const b = [0], h = [];
    while (b[b.length - 1] < end) {
        h.push(Math.round(200 + (rnd() < 0.6 ? 0 : 500 * rnd() ** 2)));
        b.push(Math.min(end, b[b.length - 1] + 50 * (1 + Math.floor(long * rnd()))));
    }
    return { D, b, h };
}

test("leaving stretches out gives the same link margins as looking at every step", () => {
    const rnd = random(5);
    let edges = 0;
    for (let n = 0; n < 1500; n++) {
        const { D, b, h } = madeUp(rnd, n), P = v3(b, h), H = heights(P);
        const radio = { ...R, f: [915, 2440, 5800][n % 3] };
        for (const B of [21, 45 + 60 * rnd(), 400]) {
            const got = linkProf(P, D, 20, radio, B), want = everyStep(H, 5, D, 20, radio, B);
            assert.equal(got.edge, want.edge, `ray ${n}`);
            assert.ok(Math.abs(got.m - want.m) < 1e-9, `ray ${n}: ${got.m} ${want.m}`);
            assert.equal(got.st, got.m < 0 ? 2 : got.m < 10 ? 1 : 0);
            if (got.edge !== null) edges++;
        }
    }
    assert.ok(edges > 1000);
});

test("other step lengths, also longer than the part of the ray that counts", () => {
    const rnd = random(9);
    let middles = 0;
    for (let n = 0; n < 600; n++) {
        const step = [1, 2, 3.3, 12, 30][n % 5], D = 20.5 + 600 * rnd() ** 2, m = Math.ceil(D / step - 1e-9);
        const b = Array.from({ length: m + 1 }, (_, k) => Math.round(10 * Math.min(k * step, D)));
        const P = v3(b, Array.from({ length: m }, () => Math.round(200 + 300 * rnd())), step), H = heights(P);
        assert.equal(P.n, m);
        const got = linkProf(P, D, 20, R, 40), want = everyStep(H, step, D, 20, R, 40);
        assert.equal(got.edge, want.edge, `ray ${n}, ${step} m`);
        assert.ok(Math.abs(got.m - want.m) < 1e-9);
        if (got.edge !== null && got.edge % step) middles++;
    }
    assert.ok(middles > 5);
});

test("the lowest altitudes are the ones found by trying every altitude from scratch", () => {
    const rnd = random(21);
    const seen = { low: 0, none: 0, between: 0 };
    for (let n = 0; n < 250; n++) {
        const { D, b, h } = madeUp(rnd, n), P = v3(b, h), H = heights(P);
        const home = { lat: 0, lon: 0 }, pts = [{ lat: 0, lon: D / 111320, plan: 30 + 90 * rnd(), ground: n % 9 ? 20 : null }];
        const radio = { ...R, sens: [-108, -95, -82][n % 3] };
        ctx.out.set({ pts, homePt: home }, { prof: { city: [P] } });
        const got = linkRay(0, 20, radio), L = Math.max(Math.hypot(D / 111320 * 111320, 0), 1);
        const at = B => everyStep(H, 5, L, 20, radio, B).m;
        const floor = need => {
            let lo = (pts[0].ground ?? 0) + 1, hi = 1000;
            const plan = pts[0].plan;   // on its side of the planned altitude
            if (at(plan) >= need) { if (at(lo) >= need) return lo; hi = plan; } else { if (at(hi) < need) return null; lo = plan; }
            for (let i = 0; i < 12; i++) { const mid = (lo + hi) / 2; if (at(mid) >= need) hi = mid; else lo = mid; }
            return hi;
        };
        assert.ok(Math.abs(got.m - at(pts[0].plan)) < 1e-9, `ray ${n}`);
        for (const [mine, want] of [[got.lostBelow, floor(0)], [got.fullFrom, floor(10)]]) {
            assert.equal(mine, want, `ray ${n}`);
            seen[want === null ? "none" : want <= 21 ? "low" : "between"]++;
        }
    }
    assert.ok(seen.low > 20 && seen.none > 20 && seen.between > 20, JSON.stringify(seen));
});

test("a plateau crossing both ignored endpoints is visible and invariant to compression", () => {
    const radio = { tx: 12, gt: 0, gr: 0, f: 2400, sens: -100 };
    const calc = (b, h) => ({ ...linkProf(v3(b, h), 1000, 0, radio, 30) });
    const long = calc([0, 100, 9900, 10000], [0, 400, 0]);
    assert.equal(long.st, 2);
    assert.equal(long.edge, 15);
    assert.deepEqual(calc([0, 100, 5000, 9900, 10000], [0, 400, 400, 0]), long);
    assert.notEqual(calc([0, 10000], [0]).st, long.st);
});

// ---- the bytes of los_profiles.py
function bytes({ ids, steps, ends, own, tables, highs = [], wide = false, bin_m = 5 }, head = {}) {
    const high = highs.length ? { high: highs.map(t => t.length) } : {};
    let text = JSON.stringify({ v: 4, rays: ids, ...head, steps: { bin_m, wide, rays: ids.length, total: tables.map(t => t.length), ...high } });
    text = Buffer.from(text);
    text = Buffer.concat([text, Buffer.alloc((8 - (4 + text.length) % 8) % 8, " ")]);
    const start = Buffer.alloc(4); start.writeUInt32LE(text.length);
    const raw = a => Buffer.from(a.buffer, a.byteOffset, a.byteLength);
    const all = Buffer.concat([start, text, ...[ids, steps, ends].map(a => raw(Int32Array.from(a))), Buffer.from(own),
        Buffer.alloc((4 - own.length % 4) % 4), ...[...tables, ...highs].map(t => raw((wide ? Int32Array : Int16Array).from(t)))]);
    return all.buffer.slice(all.byteOffset, all.byteOffset + all.length);
}

test("the binary format: shared and own tables, missing terrain, high mountains", () => {
    const r = unpackLos(bytes({ ids: [4, 9], steps: [3, 2], ends: [148, 100], own: [0, 3],
        tables: [[10, 20, 30, 40, GAP], [41, GAP], [42, GAP]] }, { info: { a: 1 } }));
    assert.equal(r.info.a, 1);
    assert.deepEqual(heights(r.prof.city[4]), [1, 2, 3]);
    assert.equal(r.prof.ob[4], r.prof.city[4]);
    assert.equal(r.prof.max[4], r.prof.city[4]);
    assert.deepEqual(["city", "ob", "max"].map(s => heights(r.prof[s][9])), [[4, NaN], [4.1, NaN], [4.2, NaN]]);
    assert.equal(r.prof.city[4].end, 14.8);
    const high = unpackLos(bytes({ ids: [0], steps: [2], ends: [100], own: [0], wide: true, tables: [[60000, -(2 ** 31)], [], []] }));
    assert.deepEqual(heights(high.prof.city[0]), [6000, NaN]);
    const whole = bytes({ ids: [0], steps: [2], ends: [100], own: [0], tables: [[1, 2], [], []] });
    assert.throws(() => unpackLos(whole.slice(0, whole.byteLength - 2)));   // cut short
    assert.deepEqual({ ...unpackLos(bytes({ ids: [], steps: [], ends: [], own: [], tables: [[], [], []] })).prof.city }, {});
});

test("the same ray from the binary format and from the text of 0.579", () => {
    const rnd = random(3);
    for (let n = 0; n < 60; n++) {
        const { D, b, h } = madeUp(rnd, n), P = v3(b, h), all = Array.from(P.h);
        const Q = unpackLos(bytes({ ids: [0], steps: [P.n], ends: [Math.round(D * 10)], own: [0], tables: [all, [], []] })).prof.city[0];
        for (const B of [30, 80]) assert.deepEqual({ ...linkProf(Q, D, 20, R, B) }, { ...linkProf(P, D, 20, R, B) });
    }
});

test("the highest of every 16 steps, sent along since 0.601, changes no number", () => {
    const rnd = random(11), ids = [], steps = [], ends = [], own = [], plain = [], tables = [[], [], []], highs = [[], [], []];
    for (let n = 0; n < 90; n++) {
        const { D, b, h } = madeUp(rnd, n), P = v3(b, h), city = Array.from(P.h);
        let bits = n % 4;   // whether it has its own heights in the other two tables
        ids.push(n); steps.push(P.n); ends.push(Math.round(D * 10)); plain.push(bits);
        for (const [t, v] of [city, city.map(x => x + 40), city.map(x => x + 90)].entries()) {
            if (t && !(bits & t)) continue;
            if (rnd() < 0.3) v[Math.floor(rnd() * v.length)] = GAP;
            tables[t].push(...v);
            for (let k = 0; k < v.length; k += 16) highs[t].push(Math.max(...v.slice(Math.max(k - 1, 0), k + 16)));
            if (v.includes(GAP)) bits |= 16 << t;
        }
        own.push(bits);
    }
    const a = unpackLos(bytes({ ids, steps, ends, own, tables, highs })), b = unpackLos(bytes({ ids, steps, ends, own: plain, tables }));
    let gaps = 0;
    for (const src of ["city", "ob", "max"]) {
        for (const j of ids) {
            const [P, Q] = [a.prof[src][j], b.prof[src][j]];
            for (const B of [30, 80]) assert.deepEqual({ ...linkProf(P, ends[j] / 10, 20, R, B) }, { ...linkProf(Q, ends[j] / 10, 20, R, B) }, `${src} ${j}`);
            assert.deepEqual([P.incomplete, [...P.top], [...P.topG]], [Q.incomplete, [...Q.top], [...Q.topG]]);
            if (P.incomplete) gaps++;
        }
    }
    assert.ok(gaps > 20 && gaps < 200, String(gaps));
});

test("every saved line-of-sight format loads", () => {
    const v2 = unpackLos({ v: 2, rays: [1, 2], prof: {
        city: { 1: [[0, 5, 5, 10], [20, 20, 30, 30]], 2: [[0, 7], [12, 12]] },
        ob: { 1: [[0, 10], [15, 15]], 2: [[0, 7], [11, 11]] },
        max: { 1: 0, 2: [[0, 7], [13, 13]] } } });
    assert.deepEqual(heights(v2.prof.city[1]), [20, 30]);
    assert.equal(v2.prof.max[1], v2.prof.city[1]);                 // 0 = the same as city
    assert.deepEqual(heights(v2.prof.max[2]), [13, 13]);
    const v1 = unpackLos({ rays: [1], prof: { city: { 1: [{ d: 0, H: 5 }, { d: 9, H: 6 }] }, ob: {}, max: {} } });
    assert.deepEqual([...v1.prof.city[1].H], [5, 6]);
    const oldest = unpackLos({ rays: [1], prof: { 1: [{ d: 0, H: 5 }] } });   // one table, no sources
    assert.deepEqual([...oldest.prof[1].d], [0]);
    assert.equal(unpackLos(null), null);
    assert.equal(unpackLos({ v: 2, rays: [3], prof: { city: { 3: null } } }).prof.city[3], EMPTY_PROF);
    // "v": 3: each run's start then the ray's end, one height per run, in whole decimetres: as v2
    const text = unpackLos({ v: 3, rays: [1, 2], prof: {
        city: { 1: [[0, 50, 100], [200, 300]], 2: [[0, 70], [120]] },
        ob: { 1: [[0, 100], [150]], 2: [[0, 70], [110]] },
        max: { 1: 0, 2: [[0, 70], [130]] } } });
    for (const src of ["city", "ob", "max"]) {
        for (const j of [1, 2]) assert.deepEqual(heights(text.prof[src][j]), heights(v2.prof[src][j]), `${src} ${j}`);
    }
    assert.equal(text.prof.max[1], text.prof.city[1]);
    const outside = unpackLos({ v: 3, rays: [6], prof: { city: { 6: [[0, 90], [55]] }, ob: { 6: 0 }, max: { 6: 0 } } });
    assert.equal(outside.prof.ob[6], outside.prof.city[6]);        // v3: "ob" 0 = the same as city too
    assert.equal(unpackLos({ v: 2, rays: [6], prof: { city: { 6: [[0, 9], [5, 5]] }, ob: { 6: 0 } } }).prof.ob[6],
                 EMPTY_PROF);                                     // not in v2
    assert.equal(unpackLos({ v: 3, rays: [4], prof: { city: { 4: [[300], []] } } }).prof.city[4], EMPTY_PROF);
});

test("a saved ray whose runs do not fit the step length is read point by point", () => {
    const P = v3([0, 5033, 12345, 20000], [100, 400, 150]);   // 5 m steps, boundaries at 503.3 and 1234.5 m
    assert.ok(!P.h && P.d.length > 300);
    assert.deepEqual([P.d[0], Math.max(...P.H), P.d[P.d.length - 1]], [0, 40, 2000]);
    assert.ok(P.d.every((x, i) => !i || x - P.d[i - 1] <= 5 + 1e-9));
    const steps = v3([0, 5050, 12350, 20000], [100, 400, 150]);
    assert.ok(Math.abs(linkProf(P, 2000, 10, R, 50).m - linkProf(steps, 2000, 10, R, 50).m) < 0.1);
    assert.equal(v3([0, 33, 60, 20000], [100, null, 150]).incomplete, false);   // next to home only
    assert.equal(linkProf(v3([0, 33, 260, 20000], [100, null, 150]), 2000, 10, R, 50).m, null);
});

test("missing interior terrain suppresses a radio estimate, including on a shared profile", () => {
    const profiles = unpackLos({ v: 3, rays: [1, 2, 3, 4], prof: {
        city: { 1: [[0, 1000], [null]], 2: [[0, 450, 500, 1000], [0, null, -30]],
                3: [[0, 1000], [0]], 4: [[0, 50, 1000], [null, 0]] },
        max: {1: 0, 2: 0, 3: 0, 4: 0}
    }}).prof.max;
    for (const j of [1, 2]) {
        assert.deepEqual({ ...linkProf(profiles[j], 100, 10, R, 50) }, { m: null, st: null, edge: null });
    }
    for (const j of [3, 4]) { // measured sea level, or a gap entirely inside the endpoint exclusion
        assert.ok(Number.isFinite(linkProf(profiles[j], 100, 10, R, 50).m));
    }
    // the v2 form too: a missing height is not 0 m
    const v2 = unpackLos({ v: 2, rays: [5], prof: { city: { 5: [[0, 45, 45, 50, 50, 100], [0, 0, null, null, -30, -30]] } } }).prof.city[5];
    assert.deepEqual({ ...linkProf(v2, 100, 10, R, 50) }, { m: null, st: null, edge: null });
    ctx.out.set({ pts: [{ lat: 0, lon: 0.0009, plan: 50, ground: 1 }], homePt: { lat: 0, lon: 0 } }, { prof: { city: [v2] } });
    const ray = linkRay(0, 10, R);
    assert.deepEqual([ray.m, ray.lostBelow, ray.fullFrom], [null, undefined, undefined]);
});

// the points of the first versions ({d, H} per point, no steps)
test("link margins on the points of the first versions", () => {
    const rnd = random(3);
    const worst = (pts, dA, hA, dB, hB, lam, ignA, ignB) => {
        const best = { v: -99, i: -1 };
        pts.forEach(({ d, Hc }, i) => {
            if (d <= dA + ignA || d >= dB - ignB) return;
            const d1 = d - dA, d2 = dB - d, v = (Hc - (hA + (hB - hA) * d1 / (dB - dA))) * Math.sqrt(2 * (d1 + d2) / (lam * d1 * d2));
            if (v > best.v) { best.v = v; best.i = i; }
        });
        return best;
    };
    for (let n = 0; n < 300; n++) {
        const D = 50 + 3000 * rnd(), pts = [], lam = 299.792458 / R.f, A = 14;
        for (let i = 0, x = 0; i < 40 && x < D; i++, x += 5 + 80 * rnd()) pts.push({ d: +x.toFixed(1), H: +(10 + 60 * rnd()).toFixed(1) });
        const P = unpackLos({ rays: [0], prof: { 0: pts.map(p => ({ ...p })) } }).prof[0];
        pts.forEach(p => { p.Hc = p.H + p.d * (D - p.d) / 1.7e7; });
        for (const B of [20, 45 + 40 * rnd(), 300]) {
            const e = worst(pts, 0, A, D, B, lam, 10, 10), got = linkProf(P, D, 12, R, B);
            let loss = J(e.v);
            if (e.v > -0.78) loss += J(worst(pts, 0, A, pts[e.i].d, pts[e.i].Hc, lam, 10, 1).v) + J(worst(pts, pts[e.i].d, pts[e.i].Hc, D, B, lam, 1, 10).v);
            const D3 = Math.sqrt(D * D + (B - A) * (B - A));
            const m = R.tx + R.gt + R.gr - (20 * Math.log10(D3 / 1000) + 20 * Math.log10(R.f) + 32.44) - loss - R.sens;
            assert.ok(Math.abs(got.m - m) < 1e-9);
            assert.equal(got.edge, e.v > -0.78 ? pts[e.i].d : null);
        }
    }
});
