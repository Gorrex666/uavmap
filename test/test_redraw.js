// What a redraw works out again and what it keeps: the height above the obstacles of every sample, the layers of
// the graph (node --test test/test_redraw.js).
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
const ctx = vm.createContext({ Infinity });
vm.runInContext("let M, graphVer = 0; const obsFor = (p, src) => p[src] ?? null;\n"
    + "const document = { createElement: () => ({ getContext: () => ({ setTransform() {} }) }) };\n"
    + part("function clearances(", "// The checked route on the map") + part("const graphLayers = {", "function copyLayer(")
    + "\nthis.out = { clearances, graphLayer, set(m) { M = m; }, ver: () => graphVer };", ctx);
const { clearances, graphLayer, set, ver } = ctx.out;

test("the samples are looked at again only when a height, the margin or the buildings changed", () => {
    const M = { wps: [{ asl: 50 }, { asl: 70 }, { asl: 70 }], pts: [
        { leg: 0, t: 0, cov: 1, city: 20, ob: 60, suspect: 9 }, { leg: 0, t: 0.5, cov: 1, city: 55, ob: 10, suspect: null },
        { leg: 1, t: 0.5, cov: 0, city: 75, ob: 10 }, { leg: 1, t: 1, cov: 0, city: null, ob: 10 }] };
    set(M);
    const states = () => M.pts.map(p => p.st), a = clearances("city", 10);
    assert.deepEqual([a.min, a.missing, a.sus, [...a.cov], states()], [-5, 1, 9, [2, 2, 0], [0, 1, 2, 1]]);
    assert.deepEqual([a.legs[0].clr, a.legs[1].clr, M.pts[1].plan, M.pts[3].clr], [5, -5, 60, null]);
    const v = ver();
    assert.equal(clearances("city", 10), a);
    assert.equal(ver(), v);
    assert.notEqual(clearances("city", 40), a);                      // the margin
    assert.deepEqual(states(), [1, 1, 2, 1]);
    clearances("ob", 40);                                            // the buildings
    assert.deepEqual(states(), [2, 0, 0, 0]);
    M.wps[0].asl = 110;                                              // an altitude, or the home height
    assert.equal(clearances("ob", 40).min, 50);
    assert.equal(ver(), v + 3);                                      // the graph is drawn again each time
    set({ ...M, clear: undefined });                                 // another check
    clearances("ob", 40);
    assert.equal(ver(), v + 4);
});

test("a layer of the graph is drawn again only when what it shows changed", () => {
    let drawn = 0;
    const layer = (...key) => graphLayer("walls", key, 10, 10, 1, () => { drawn++; }), a = layer(1, 800, "black");
    assert.equal(layer(1, 800, "black"), a);
    assert.equal(drawn, 1);
    assert.notEqual(layer(2, 800, "black"), a);
    layer(2, 900, "black"); layer(2, 900, "white"); layer(2, 900, "white");
    assert.equal(drawn, 4);
    assert.equal(layer(2, 900, "white").canvas, a.canvas);           // one picture per layer, used again
});

test("the round horizon has the same shape whatever the dots of its canvas", () => {
    const panel = fs.readFileSync(path.join(__dirname, "..", "static", "panel.js"), "utf8");
    const from = panel.indexOf("  function horizon("), to = panel.indexOf("// Flight display (panel_style = pfd)");
    assert.ok(from > 0 && to > from);
    const horizon = vm.runInNewContext("const inv = {}, has = v => v != null;\n" + panel.slice(from, to) + "\nhorizon;");
    const circles = width => {
        const seen = [], g = new Proxy({}, { set: () => true, get: (_, what) => (...a) => { if (what === "arc") seen.push(a.slice(0, 3).map(v => v / width)); } });
        horizon({ width, getContext: () => g }, 5, 10);
        return seen;
    };
    const a = circles(540), b = circles(254);
    assert.ok(a.length);
    a.forEach((c, i) => c.forEach((v, j) => assert.ok(Math.abs(v - b[i][j]) < 1e-9, `${v} ${b[i][j]}`)));
});

test("the graph's canvas is made once at 125 and 150 % too, not at every draw", () => {
    for (const [r, W] of [[1.5, 915], [1.25, 803], [1, 800], [2, 777]]) {
        let made = 0, w = 0, h = 0;
        const canvas = {   // as a browser's: a size in whole dots, the rest cut off
            clientWidth: W, clientHeight: 301, getContext: () => ({ setTransform() {}, clearRect() {} }),
            get width() { return w; }, set width(v) { made++; w = Math.trunc(v); },
            get height() { return h; }, set height(v) { h = Math.trunc(v); }
        };
        const c = vm.createContext({ window: { devicePixelRatio: r }, $: () => canvas, M: null });
        vm.runInContext(part("let chartSize = null;", "  GX = graphLeft(g, compare);") + "}\nthis.draw = draw;", c);
        for (let i = 0; i < 5; i++) c.draw();
        assert.equal(made, 1, `${r}: ${W}`);
        assert.deepEqual([w, h], [Math.round(W * r), Math.round(301 * r)]);
    }
});
