// The page's radio maths on compact profiles: same numbers as the old per-point objects,
// and every saved line-of-sight format still loads (node --test test/test_page_los.js).
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const app = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
const part = (from, to) => app.slice(app.indexOf(from), app.indexOf(to));
const ctx = vm.createContext({ Float64Array, Math, Map, Object, Array });
vm.runInContext("const HOME_AGL = 2, IGNORE_M = 10, WEAK_DB = 10;\n"
    + part("function J(v)", "// lowest UAV altitude") + part("// Each ray's profile, kept as", "// the line of sight for the loaded mission")
    + "\nthis.out = { linkProf, unpackLos, EMPTY_PROF };", ctx);
const { linkProf, unpackLos, EMPTY_PROF } = ctx.out;

test("a plateau crossing both ignored endpoints is visible and invariant to compression", () => {
    const R = {tx:12,gt:0,gr:0,f:2400,sens:-100};
    const calc = profile => linkProf(unpackLos({v:3,prof:{city:{0:profile}}}).prof.city[0],1000,0,R,30);
    const long = calc([[0,100,9900,10000],[0,400,0]]);
    const split = calc([[0,100,5000,9900,10000],[0,400,400,0]]);
    const dense = Array.from({length:201}, (_,i)=>({ d:i*5, H:i>=2 && i<=198 ? 40 : 0 }));
    assert.equal(long.st,2);
    assert.equal(long.edge,15);
    assert.deepEqual(split,long);
    assert.ok(Math.abs(long.m-oldLinkProf(dense,1000,0,R,30).m)<1e-9);
    assert.notEqual(calc([[0,10000],[0]]).st,long.st);
});

// the version before compact profiles, kept here as the reference
function J(v) { return v > -0.78 ? 6.9 + 20 * Math.log10(Math.sqrt((v - 0.1) * (v - 0.1) + 1) + v - 0.1) : 0; }
function oldWorst(pts, dA, hA, dB, hB, lam, ignA, ignB) {
    const best = { v: -99, i: -1 };
    for (let i = 0; i < pts.length; i++) {
        const d = pts[i].d;
        if (d <= dA + ignA || d >= dB - ignB) continue;
        const d1 = d - dA, d2 = dB - d, h = pts[i].Hc - (hA + (hB - hA) * d1 / (dB - dA));
        const v = h * Math.sqrt(2 * (d1 + d2) / (lam * d1 * d2));
        if (v > best.v) { best.v = v; best.i = i; }
    }
    return best;
}
function oldLinkProf(pts, D, homeEle, R, B) {
    const lam = 299.792458 / R.f, A = homeEle + 2, Re = 8.5e6, ig = 10;
    pts.forEach(p => { p.Hc = p.H + p.d * (D - p.d) / (2 * Re); });
    const e = oldWorst(pts, 0, A, D, B, lam, ig, ig);
    let loss = J(e.v);
    if (e.i >= 0 && e.v > -0.78) {
        const E = pts[e.i];
        loss += J(oldWorst(pts, 0, A, E.d, E.Hc, lam, ig, 1).v) + J(oldWorst(pts, E.d, E.Hc, D, B, lam, 1, ig).v);
    }
    const D3 = Math.sqrt(D * D + (B - A) * (B - A));
    const fspl = D3 < 1 ? 0 : 20 * Math.log10(D3 / 1000) + 20 * Math.log10(R.f) + 32.44;
    const m = R.tx + R.gt + R.gr - fspl - loss - R.sens;
    return { m, st: m < 0 ? 2 : (m < 10 ? 1 : 0), edge: e.i >= 0 && e.v > -0.78 ? pts[e.i].d : null };
}

test("link margins equal the old per-point version", () => {
    let seed = 3;
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const R = { f: 2440, tx: 20, gt: 2, gr: 2, sens: -108 };
    for (let n = 0; n < 300; n++) {
        const D = 50 + 3000 * rnd(), k = Math.floor(rnd() * 40);
        const d = [], H = [];
        for (let i = 0, x = 0; i < k && x < D; i++, x += 5 + 80 * rnd()) { d.push(+x.toFixed(1)); H.push(+(10 + 60 * rnd()).toFixed(1)); }
        const objs = d.map((x, i) => ({ d: x, H: H[i] }));
        const P = { d: Float64Array.from(d), H: Float64Array.from(H) };
        for (const B of [20, 45 + 40 * rnd(), 300]) {
            const a = linkProf(P, D, 12, R, B), b = oldLinkProf(objs, D, 12, R, B);
            assert.deepEqual({ ...a }, b);
        }
    }
});

test("every saved line-of-sight format loads", () => {
    const v2 = unpackLos({ v: 2, rays: [1, 2], prof: {
        city: { 1: [[0, 5, 5, 10], [20, 20, 30, 30]], 2: [[0, 7], [12, 12]] },
        ob: { 1: [[0, 10], [15, 15]], 2: [[0, 7], [11, 11]] },
        max: { 1: 0, 2: [[0, 7], [13, 13]] } } });
    assert.deepEqual([...v2.prof.city[1].d], [0, 5, 5, 10]);
    assert.equal(v2.prof.max[1], v2.prof.city[1]);                 // 0 = the same as city
    assert.deepEqual([...v2.prof.max[2].H], [13, 13]);
    const v1 = unpackLos({ rays: [1], prof: { city: { 1: [{ d: 0, H: 5 }, { d: 9, H: 6 }] }, ob: {}, max: {} } });
    assert.deepEqual([...v1.prof.city[1].H], [5, 6]);
    const oldest = unpackLos({ rays: [1], prof: { 1: [{ d: 0, H: 5 }] } });   // one table, no sources
    assert.deepEqual([...oldest.prof[1].d], [0]);
    assert.equal(unpackLos(null), null);
    assert.equal(unpackLos({ v: 2, rays: [3], prof: { city: { 3: null } } }).prof.city[3], EMPTY_PROF);
    // "v": 3: each run's start then the ray's end, one height per run, in whole decimetres:
    // the same arrays as v2
    const v3 = unpackLos({ v: 3, rays: [1, 2], prof: {
        city: { 1: [[0, 50, 100], [200, 300]], 2: [[0, 70], [120]] },
        ob: { 1: [[0, 100], [150]], 2: [[0, 70], [110]] },
        max: { 1: 0, 2: [[0, 70], [130]] } } });
    for (const src of ["city", "ob", "max"]) {
        for (const j of [1, 2]) {
            assert.deepEqual([...v3.prof[src][j].d], [...v2.prof[src][j].d], `${src} ${j}`);
            assert.deepEqual([...v3.prof[src][j].H], [...v2.prof[src][j].H], `${src} ${j}`);
        }
    }
    assert.equal(v3.prof.max[1], v3.prof.city[1]);
    const outside = unpackLos({ v: 3, rays: [6], prof: { city: { 6: [[0, 90], [55]] }, ob: { 6: 0 }, max: { 6: 0 } } });
    assert.equal(outside.prof.ob[6], outside.prof.city[6]);        // v3: "ob" 0 = the same as city too
    assert.equal(unpackLos({ v: 2, rays: [6], prof: { city: { 6: [[0, 9], [5, 5]] }, ob: { 6: 0 } } }).prof.ob[6],
                 EMPTY_PROF);                                     // not in v2
    assert.deepEqual([...unpackLos({ v: 3, rays: [4], prof: { city: { 4: [[300], []] } } }).prof.city[4].d], []);
    // decimetres / 10 = the number the decimal text gave (what the server's np.round makes)
    const one = unpackLos({ v: 3, rays: [5], prof: { city: { 5: [[3, 12345, 98761], [123, 4567]] } } }).prof.city[5];
    assert.deepEqual([...one.d], [0.3, 1234.5, 1234.5, 9876.1]);
    assert.deepEqual([...one.H], [12.3, 12.3, 456.7, 456.7]);
});

test("missing interior terrain suppresses a radio estimate, including on a shared profile", () => {
    const profiles = unpackLos({ v: 3, rays: [1, 2, 3, 4], prof: {
        city: { 1: [[0, 1000], [null]], 2: [[0, 450, 500, 1000], [0, null, -30]],
                3: [[0, 1000], [0]], 4: [[0, 50, 1000], [null, 0]] },
        max: {1: 0, 2: 0, 3: 0, 4: 0}
    }}).prof.max;
    const R = { f: 2440, tx: 20, gt: 2, gr: 2, sens: -108 };
    for (const j of [1, 2]) {
        assert.deepEqual({ ...linkProf(profiles[j], 100, 10, R, 50) }, { m: null, st: null, edge: null });
    }
    for (const j of [3, 4]) { // measured sea level, or a gap entirely inside the endpoint exclusion
        assert.ok(Number.isFinite(linkProf(profiles[j], 100, 10, R, 50).m));
    }
    // the v2 form too: a missing height is not 0 m
    const v2 = unpackLos({ v: 2, rays: [5], prof: { city: { 5: [[0, 450, 450, 500, 500, 1000], [0, 0, null, null, -30, -30]] } } }).prof.city[5];
    assert.ok(v2.incomplete && Number.isNaN(v2.H[2]));
    assert.deepEqual({ ...linkProf(v2, 100, 10, R, 50) }, { m: null, st: null, edge: null });
});

// 0.579: whole stretches that cannot be the worst edge are skipped. The same numbers as looking at
// every step (the loops of 0.578, kept here as the reference).
function everyStep(P, D, homeEle, R, B) {
    const lam = 299.792458 / R.f, A = homeEle + 2, Hat = (H, x) => H + x * (D - x) / 1.7e7;
    const worst = (dA, hA, dB, hB, ignA, ignB) => {
        let best = { v: -99, x: null, h: null };
        const left = dA + ignA, right = dB - ignB;
        const see = (x, hc, ties) => {
            const a = x - dA, b = dB - x, v = (hc - hA - (hB - hA) * a / (dB - dA)) * Math.sqrt(2 * (a + b) / (lam * a * b));
            if (v > best.v || (ties && v === best.v && x < best.x)) best = { v, x, h: hc };
        };
        for (let i = 0; i < P.d.length; i++) if (P.d[i] > left && P.d[i] < right) see(P.d[i], Hat(P.H[i], P.d[i]));
        for (let i = 0; i + 1 < P.d.length; i += 2) {
            const lo = P.d[i], hi = P.d[i + 1], end = Math.min(hi, right);
            if (hi <= left || lo >= right) continue;
            let x = lo + Math.max(1, Math.floor((left - lo) / P.step) + 1) * P.step;
            if (dA === 0 && dB === D && x >= end && lo <= left && hi >= right) x = (left + right) / 2;
            for (; x < end; x += P.step) see(x, Hat(P.H[i], x), true);
        }
        return best;
    };
    const e = worst(0, A, D, B, 10, 10);
    let loss = J(e.v);
    if (e.v > -0.78) loss += J(worst(0, A, e.x, e.h, 10, 1).v) + J(worst(e.x, e.h, D, B, 1, 10).v);
    const D3 = Math.sqrt(D * D + (B - A) * (B - A));
    return { m: R.tx + R.gt + R.gr - (20 * Math.log10(D3 / 1000) + 20 * Math.log10(R.f) + 32.44) - loss - R.sens,
             edge: e.v > -0.78 ? e.x : null };
}

test("skipping stretches gives the same link margins as looking at every step", () => {
    let seed = 5, edges = 0;
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    for (let n = 0; n < 1500; n++) {
        const D = Math.round(20 + 9000 * rnd() ** 2) + (n % 3 ? 0 : 0.3), end = Math.round(D * 10), long = rnd() < 0.5 ? 6 : 300;
        const b = [0], h = [];
        while (b[b.length - 1] < end) {
            h.push(Math.round(200 + (rnd() < 0.6 ? 0 : 500 * rnd() ** 2)));
            b.push(Math.min(end, b[b.length - 1] + 50 * (1 + Math.floor(long * rnd()))));
        }
        const P = unpackLos({ v: 3, prof: { city: { 0: [b, h] } }, info: { bin_m: 5 } }).prof.city[0];
        const R = { f: [915, 2440, 5800][n % 3], tx: 20, gt: 2, gr: 2, sens: -108 };
        for (const B of [21, 45 + 60 * rnd(), 400]) {
            const got = linkProf(P, D, 20, R, B), want = everyStep(P, D, 20, R, B);
            assert.equal(got.edge, want.edge, `ray ${n}`);
            assert.ok(Math.abs(got.m - want.m) < 1e-9, `ray ${n}: ${got.m} ${want.m}`);
            if (got.edge !== null) edges++;
        }
    }
    assert.ok(edges > 1000);
});
