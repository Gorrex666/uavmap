// The video receiver settings popup (static/video_settings.js place()): beside the left panel, and inside the
// window also when the panel is the whole width (a narrow window puts it on top) (node --test test/test_video_popup.js).
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const src = fs.readFileSync(path.join(__dirname, "..", "static", "video_settings.js"), "utf8");
const from = src.indexOf("  function place()"), to = src.indexOf("  function open()");

function placed(asideRight, innerWidth) {   // the popup's left edge, px
    assert.ok(from > 0 && to > from);
    const pop = { style: {}, offsetWidth: 330, offsetHeight: 500 };
    const btn = { closest: () => ({ getBoundingClientRect: () => ({ right: asideRight }) }),
        getBoundingClientRect: () => ({ top: 300, right: asideRight - 20 }) };
    vm.runInContext(src.slice(from, to) + "place();", vm.createContext({ Math, btn, pop, innerWidth, innerHeight: 900 }));
    return parseFloat(pop.style.left);
}

test("the popup opens beside the left panel", () => {
    assert.equal(placed(320, 1300), 326);
});

test("in a narrow window (the panel the whole width) the popup stays inside the window", () => {
    const left = placed(700, 700);
    assert.ok(left >= 0 && left + 330 <= 700, `left ${left}`);
});
