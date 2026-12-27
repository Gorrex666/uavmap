// The page's own numbers (static/app.js) for a saved route check and line of sight, in the form of the standalone
// window's --numbers (native/window/numbers.c). Used by test_window.py; by hand:
//   node test/window_page.js CHECK LOS city|ob|max RADIO MARGIN HOME_ALT|- auto|asl|rel [PORT of a running uavmap]
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const app = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
function part(from, to) {
    if (!app.includes(from) || app.indexOf(to) <= app.indexOf(from)) throw new Error(`app.js has no ${from} ... ${to}`);
    return app.slice(app.indexOf(from), app.indexOf(to));
}
const R = Math.PI / 180;
function distance(a, b) {   // Leaflet's map.distance()
    const p = v => (Array.isArray(v) ? v : [v.lat, v.lng]), [la, lo] = p(a), [lb, mo] = p(b);
    const s = Math.sin((lb - la) * R / 2), t = Math.sin((mo - lo) * R / 2), q = s * s + Math.cos(la * R) * Math.cos(lb * R) * t * t;
    return 6371000 * 2 * Math.atan2(Math.sqrt(q), Math.sqrt(1 - q));
}
const buffer = file => { const b = fs.readFileSync(file); return b.buffer.slice(b.byteOffset, b.byteOffset + b.length); };

async function numbers(check, los, { src, radio, margin, homeAlt, mode }, shapes) {
    const control = { clr: { value: String(margin) }, radio: { selectedIndex: radio }, src: { value: src } };
    const ctx = vm.createContext({ ArrayBuffer, DataView, TextDecoder, Float64Array, Float32Array, Int32Array, Int16Array, Uint8Array,
        Math, Map, Set, Object, Array, JSON, Infinity, Promise, Error, map: { distance }, $: id => control[id], request: async (u, o) => shapes(JSON.parse(o.body).points) });
    vm.runInContext("const HOME_AGL = 2, IGNORE_M = 10, WEAK_DB = 10, RADIOS = " + part("const RADIOS = [", "// Leaflet moves every").slice("const RADIOS = ".length)
        + "; let M, LOS, graphVer = 0, peaks = [], home; const osdMark = () => {};\n"
        + part("function obsFor(", "function render() {") + part("// Each sample stands for the route", "// The part of the route of samples")
        + part("function clearances(", "// The checked route on the map") + part("function rayGeom(", "// click a radio obstacle")
        + part("let obSel = null, chosenOb", "function obStretches(") + part("function radioNow(", "map.on('zoomend', () => { if (M?.clear)")
        + part("class Sample {", "// runs of equal height") + `
        let done = null;
        function render() { radioNow(home); if (!shapesAsked && done) done(); }
        this.out = (check, los, homeAlt, mode, margin) => new Promise(ok => {
            M = checkFile(check); LOS = los && losFile(los); M.homePt = M.home_pt;
            home = homeAlt ?? M.home; const ground = M.home ?? home;
            M.wps.forEach(w => { w.asl = mode === 'asl' || (mode === 'auto' && (w.p3 & 1)) ? w.alt : ground + w.alt; });
            const c = clearances(source(), margin), finish = () => { exactProfile(); ok({ M, LOS, peaks, peakShift, clear: c, links: LOS && LOS._links.at }); };
            done = finish; radioNow(home);
            if (!shapesAsked) finish();
        });`, ctx);
    const r = await ctx.out(buffer(check), los && buffer(los), homeAlt, mode, margin), { M, LOS, clear } = r;
    const col = f => Array.from(M.pts, f), worst = Object.values(clear.legs).filter(p => p.st > 0);
    const out = { plan: col(p => p.plan), obs: col(p => p.obs), clr: col(p => p.clr), top: col(p => p.lineTop), st: col(p => p.st), bars: Array.from(M.bars) };
    if (LOS) {
        const k = new Map(Array.from(LOS.rays, (j, i) => [j, i])), inf = v => (v === null ? "inf" : v), towers = r.peaks.flatMap(p => p.parts);
        Object.assign(out, { m: r.links.map(a => a.m), edge: r.links.map(a => a.edge), H: r.links.map(a => a.H), lost: r.links.map(a => (a.m === null ? null : inf(a.lostBelow))),
            full: r.links.map(a => (a.m === null ? null : inf(a.fullFrom))), link: col(p => k.get(p.radio.ray)), of: col(p => towers.indexOf(p.tower)),
            tower_lat: towers.map(g => g.lat), tower_lon: towers.map(g => g.lon), tower_db: towers.map(g => g.db), tower_len: towers.map(g => g.len), tower_peak: towers.map(g => g.rank),
            peak_db: r.peaks.map(p => p.db), peak_len: r.peaks.map(p => p.len),
            peak_lost: r.peaks.map(p => p.lost), peak_fix: r.peaks.map(p => (p.fix === Infinity ? "inf" : p.fix)), peak_weak: r.peaks.map(p => p.weakRuns.length),
            peak_gone: r.peaks.map(p => p.lostRuns.length), peak_worst: r.peaks.map(p => M.pts.indexOf(p.worst)) });
        const to = towers.flatMap(g => [12, 13.5, 15].map(z => r.peakShift(g, z)));
        Object.assign(out, { shift_x: to.map(v => v[0]), shift_y: to.map(v => v[1]) });
    }
    const sum = M.radio.sum;
    return { ...out, min: clear.min === Infinity ? -1 : clear.min, missing: clear.missing, unsafe: worst.filter(p => p.st === 2).length, worst: worst.length,
             weak: LOS ? sum.weak : 0, unknown: LOS ? sum.unknown : 0, lost_at: LOS && sum.lost ? M.pts.indexOf(sum.lost) : -1 };
}
// The first difference between two answers, or null.
function differ(a, b, tolerance = 1e-5) {
    let near = tolerance;
    const same = (x, y) => x === y || (typeof x === "number" && typeof y === "number" && Math.abs(x - y) <= near);
    for (const k of Object.keys(a)) {
        near = k === "bars" ? 0.01 : tolerance;   // 4 byte numbers in the window: only drawn
        if (!Array.isArray(a[k])) { if (!same(a[k], b[k])) return `${k}: ${a[k]} ${b[k]}`; continue; }
        if (!b[k] || a[k].length !== b[k].length) return `${k}: ${a[k].length} values, ${b[k] && b[k].length}`;
        const i = a[k].findIndex((v, n) => !same(v, b[k][n]));
        if (i >= 0) return `${k}[${i}]: ${a[k][i]} ${b[k][i]}`;
    }
    return null;
}
module.exports = { numbers, differ };

if (require.main === module) {
    const [check, los, src, radio, margin, homeAlt, mode, port = 8766] = process.argv.slice(2);
    const shapes = async points => (await fetch(`http://127.0.0.1:${port}/api/building_shapes`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ points }) })).json();
    numbers(check, los === "-" ? null : los, { src, radio: +radio, margin: +margin, homeAlt: homeAlt === "-" ? null : +homeAlt, mode }, shapes)
        .then(r => fs.writeSync(1, JSON.stringify(r)));
}
