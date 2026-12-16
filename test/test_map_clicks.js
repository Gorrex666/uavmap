// The mouse on the map: right click = the menu, middle click = the target, double click = a waypoint; the left button
// alone never opens the menu (node --test test/test_map_clicks.js).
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

function page() {
    const on = {}, doc = {}, el = {}, done = [];
    const $ = id => el[id] ??= { hidden: true, on: {}, contains: () => false, addEventListener(k, f) { this.on[k] = f; }, getBoundingClientRect: () => ({ left: 100, top: 50 }) };
    const ctx = vm.createContext({ Math, $, performance: { now: () => 10000 },
        document: { addEventListener: (k, f) => { (doc[k] ??= []).push(f); } }, window: { addEventListener: () => {} },
        map: { on: (ks, f) => ks.split(" ").forEach(k => (on[k] ??= []).push(f)), containerPointToLatLng: p => ({ lat: p[1], lng: p[0] }) },
        addHere: () => done.push("waypoint"), setTarget: t => done.push(`target ${t.lon},${t.lat}`), opened: (x, y) => { $("mapmenu").hidden = false; done.push(`menu ${x},${y}`); } });
    vm.runInContext("let picking = false, pickedAt = -1e9, lastMapClick = 0, areaDrawing = false;\n"
        + part("map.on('dblclick'", "const MENU_ICON") + part("function closeMapMenu()", "function openMapMenu(") + "const openMapMenu = opened;\n"
        + part("document.addEventListener('keydown', e => {\n  if (e.key === 'Escape' && !$('mapmenu')", "$('savemission').onclick")
        + "\nthis.set = o => { if ('chosen' in o) chosen = o.chosen; if ('areaDrawing' in o) areaDrawing = o.areaDrawing; };", ctx);
    const fire = (k, e = {}) => (on[k] || []).forEach(f => f(e)), press = () => doc.pointerdown.forEach(f => f({ target: {} }));
    return { done, set: ctx.set, menu: () => !$("mapmenu").hidden,
        left(detail = 1) { press(); fire("click", { containerPoint: { x: 1, y: 1 }, originalEvent: { detail } }); if (detail === 2) fire("dblclick", { latlng: {} }); },
        right(x, y) { press(); let own = true; fire("contextmenu", { containerPoint: { x, y }, originalEvent: { preventDefault() { own = false; } } }); assert.ok(!own); },
        middle(x, y, to = [x, y], target = { closest: () => null }) { const e = (cx, cy) => ({ button: 1, clientX: cx, clientY: cy, target, preventDefault() {} }); press(); $("map").on.mousedown(e(x, y)); $("map").on.mouseup(e(...to)); } };
}

test("right click opens the menu, at another place too; a left click only closes it", () => {
    const p = page();
    p.right(30, 40); p.right(300, 40);
    assert.deepEqual(p.done, ["menu 30,40", "menu 300,40"]); assert.ok(p.menu());
    p.left(); assert.ok(!p.menu());
    p.left(); p.left(); assert.ok(!p.menu()); assert.equal(p.done.length, 2);
    p.set({ areaDrawing: true }); p.right(30, 40); p.middle(130, 90); assert.equal(p.done.length, 2);   // an area is being drawn
});

test("middle click places the target; not after a drag or on a button", () => {
    const p = page();
    p.middle(130, 90); assert.deepEqual(p.done, ["target 30,40"]);
    p.middle(130, 90, [160, 90]); p.middle(130, 90, undefined, { closest: () => ({}) });
    assert.equal(p.done.length, 1); assert.ok(!p.menu());
});

test("double click adds one waypoint, also right after the menu; a line of the menu clicked twice adds none", () => {
    const p = page();
    p.left(); p.left(2); assert.deepEqual(p.done, ["waypoint"]);
    p.set({ chosen: true }); p.left(2); assert.equal(p.done.length, 1);
    p.left(); p.left(2); assert.equal(p.done.length, 2);
    p.set({ chosen: true }); p.left(); p.left(2); assert.equal(p.done.length, 3);
});
