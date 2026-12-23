// The maximize button of the video window on top (static/panel.js maximize(), videoWindow()): the browser limits that
// window's size, so the video moves to an ordinary window as big as the screen (node --test test/test_video_maximize.js).
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const src = fs.readFileSync(path.join(__dirname, "..", "static", "panel.js"), "utf8");
const from = src.indexOf("  function maximize(pip)"), to = src.indexOf("  return { create, videoWindow");

// a video window (grow = the button is there) in a made-up browser; opens = window.open() works
function videoWindow({ onTop = true, opens = true } = {}) {
    assert.ok(from > 0 && to > from);
    const said = [], opened = [], on = {}, parts = {}, classes = {};
    const doc = { hidden: false, addEventListener: (n, f) => { on[n] = f; } };
    const root = { classList: { toggle: (c, v) => { classes[c] = v; } }, querySelector: c => parts[c] ||= {} };
    doc.createElement = () => root;
    const big = {};
    const win = { document: doc, closed: false, setInterval: () => 1, clearInterval() {},
        screen: { availLeft: 1920, availTop: 0, availWidth: 1920, availHeight: 1040 },
        addEventListener: (n, f) => { on[n] = f; },
        open: (...a) => { opened.push(a); return opens ? big : null; },
        // as Chrome: a closing window is hidden too
        close() { win.closed = true; on.pagehide(); doc.hidden = true; on.visibilitychange(); } };
    doc.defaultView = win;
    const box = vm.createContext({ URL, Object, HTML: "<svg></svg>", location: { href: "http://127.0.0.1:8766/" }, videoWin: win,
        Video: () => ({ close() {} }), VideoWindows: { here: v => said.push(v), closer() {} },
        outer: { ownerDocument: doc, replaceChildren() {} } });
    vm.runInContext(src.slice(from, to) + `videoWindow(outer${onTop ? ", maximize" : ""});`, box);
    return { said, opened, win, big, classes, html: root.innerHTML, box, press: () => parts[".vmax"].onclick() };
}

test("maximize: an ordinary window as big as the screen it is on, and the one on top closes", () => {
    const w = videoWindow();
    assert.equal(w.classes.canmax, true);
    w.press();
    assert.deepEqual(w.opened, [["http://127.0.0.1:8766/video", "uavvideo", "left=1920,top=0,width=1920,height=1040"]]);
    assert.equal(w.win.closed, true);
    assert.equal(w.box.videoWin, w.big);          // the panel's button closes the big one now
    assert.ok(!w.said.includes(false), "the flight panels got the video in between");
});

test("the browser refuses the big window: the one on top stays", () => {
    const w = videoWindow({ opens: false });
    w.press();
    assert.equal(w.win.closed, false);
    assert.equal(w.box.videoWin, w.win);
});

test("closed by hand, the video goes back to the flight panels", () => {
    const w = videoWindow();
    w.win.close();
    assert.equal(w.said.at(-1), false);
});

test("an ordinary video window has no such button: its frame has one", () => {
    const w = videoWindow({ onTop: false });
    assert.equal(w.classes.canmax, false);
    assert.match(w.html, /class="vmax"[^>]* hidden>/);
});
