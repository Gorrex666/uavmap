// Click on the map = the menu, middle click = the roof height there, double click = a waypoint and no menu
// (node --test test/test_map_clicks.js).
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
    let now = 10000, timers = [];
    const $ = id => el[id] ??= { hidden: true, on: {}, contains: () => false, addEventListener(k, f) { this.on[k] = f; }, getBoundingClientRect: () => ({ left: 100, top: 50 }) };
    const ctx = vm.createContext({ Math, $, performance: { now: () => now }, clearTimeout: t => { timers = timers.filter(x => x !== t); },
        setTimeout: (f, ms) => { const t = { f, at: now + ms }; timers.push(t); return t; },
        document: { addEventListener: (k, f) => { (doc[k] ??= []).push(f); } }, window: { addEventListener: () => {} },
        map: { on: (ks, f) => ks.split(" ").forEach(k => (on[k] ??= []).push(f)), containerPointToLatLng: p => ({ at: [...p] }) },
        addHere: () => done.push("waypoint"), roofLabel: ll => done.push(`roof ${ll.at}`), opened: (x, y) => { $("mapmenu").hidden = false; done.push(`menu ${x},${y}`); } });
    vm.runInContext("let picking = false, pickedAt = -1e9, wpDragging = false, lastDragEvent = -1e9, areaDrawing = false;\n"
        + part("const MENU_WAIT_MS", "function openMapMenu(") + part("map.on('dblclick'", "// ---- click on the map: a small menu") + "const openMapMenu = opened;\n"
        + part("document.addEventListener('keydown', e => {\n  if (e.key === 'Escape') clearTimeout(menuTimer)", "$('savemission').onclick")
        + "\nthis.set = o => { if ('picking' in o) picking = o.picking; if ('dragged' in o) lastDragEvent = o.dragged; if ('chosen' in o) chosen = o.chosen; };", ctx);
    const fire = (k, e = {}) => (on[k] || []).forEach(f => f(e)), wait = ms => { now += ms; const due = timers.filter(t => t.at <= now); timers = timers.filter(t => t.at > now); due.forEach(t => t.f()); };
    const press = (x = 0, y = 0) => doc.pointerdown.forEach(f => f({ target: {}, clientX: x, clientY: y }));
    return { done, wait, fire, press, now: () => now, set: ctx.set, menu: () => !$("mapmenu").hidden,
        click(x = 10, y = 20, detail = 1, from = [x, y]) { press(...from); fire("click", { containerPoint: { x, y }, originalEvent: { detail, clientX: x, clientY: y } }); },
        middle(x, y, to = [x, y], target = { closest: () => null }) { const e = (cx, cy) => ({ button: 1, clientX: cx, clientY: cy, target, preventDefault() {} }); press(); $("map").on.mousedown(e(x, y)); $("map").on.mouseup(e(...to)); } };
}

test("click: the menu; the next click only closes it", () => {
    const p = page();
    p.click(30, 40); assert.deepEqual(p.done, []); p.wait(200);
    assert.deepEqual(p.done, ["menu 30,40"]); assert.ok(p.menu());
    p.wait(900); p.click(300, 40); p.wait(900);
    assert.ok(!p.menu()); assert.equal(p.done.length, 1);
    p.click(300, 40); p.wait(200); assert.deepEqual(p.done[1], "menu 300,40");
});

test("double click: a waypoint, no menu, fast or slow", () => {
    for (const gap of [80, 150, 350, 480]) {
        const p = page();
        p.click(); p.wait(gap); p.click(10, 20, 2); p.fire("dblclick", { latlng: {} }); p.wait(1000);
        assert.equal(p.done.filter(x => x === "waypoint").length, 1); assert.ok(!p.menu(), `${gap} ms`);
        assert.equal(p.done.length, gap < 200 ? 1 : 2);   // a slow one shows the menu in between
    }
});

test("middle click: the roof height, also with the menu open; not after a drag or on a button", () => {
    const p = page();
    p.middle(130, 90); assert.deepEqual(p.done, ["roof 30,40"]);
    p.click(); p.wait(200); p.middle(150, 90); assert.ok(!p.menu()); assert.equal(p.done[2], "roof 50,40");
    p.middle(130, 90, [160, 90]); p.middle(130, 90, undefined, { closest: () => ({}) }); p.wait(500);
    assert.equal(p.done.length, 3);
});

test("no menu: a click that closes a waypoint's box, sets home, ends a drag, or the map moves", () => {
    const p = page();
    p.press(1, 1); p.fire("popupclose", { popup: { options: { className: "wppopup" } } }); p.fire("click", { containerPoint: { x: 1, y: 1 }, originalEvent: { detail: 1, clientX: 1, clientY: 1 } }); p.wait(900);
    p.click(90, 20, 1, [10, 20]); p.wait(900);   // pressed on a label, released on the map
    p.set({ chosen: true }); p.wait(90); p.click(10, 20, 2); p.fire("dblclick", { latlng: {} }); p.wait(900);   // a line of the menu clicked twice
    p.set({ picking: true }); p.click(); p.middle(130, 90); p.wait(900); p.set({ picking: false });
    p.set({ dragged: p.now() }); p.click(); p.wait(900);
    p.click(); p.wait(50); p.fire("movestart"); p.wait(900);
    assert.deepEqual(p.done, []);
    p.press(); p.fire("popupclose", { popup: { options: { className: "roofpop" } } }); p.click(); p.wait(900);
    assert.equal(p.done.length, 1);
    p.click(); p.wait(900); p.set({ chosen: true }); p.wait(100); p.click(); p.wait(90); p.click(10, 20, 2); p.fire("dblclick", { latlng: {} }); p.wait(900);
    assert.equal(p.done[1], "waypoint");   // right after the menu: a real double click counts
});
