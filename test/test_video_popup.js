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

test("Quality = Sound only: the settings of the picture are not shown, the others stay", () => {
    const shown = quality => {
        const els = {};
        for (const m of src.matchAll(/^    \['(\w+)', '([^']+)'(,?)/gm))
            for (const id of m[1] === "h" ? [`vph_${m[2]}`] : [`vpl_${m[1]}`, `vpc_${m[1]}`]) els[id] = { style: {} };
        els.vp_quality = { value: quality };
        const list = src.match(/  const PICTURE = \[.*\];/)[0], at = src.indexOf("  function soundOnly()");
        vm.runInNewContext(`${list}\n${src.slice(at, src.indexOf("  function flow()"))}\nsoundOnly();`, { $v: id => els[id] || null });
        return Object.keys(els).filter(k => k !== "vp_quality" && els[k].style.display !== "none");
    };
    const all = shown("full"), only = shown("sound");
    assert.ok(all.includes("vpl_sound") && all.includes("vph_Picture"));
    for (const id of ["vpl_channel_mhz", "vpl_quality", "vpc_quality", "vpl_antennas", "vph_Receiver", "vph_Program", "vpl_extra_options"]) assert.ok(only.includes(id), id);
    for (const id of ["vpl_colour", "vpl_sound", "vpc_sound", "vph_Picture", "vpl_picture_size", "vpl_max_fps", "vpl_stats"]) assert.ok(!only.includes(id), id);
});

test("the line at the top: what is heard of the sound beside the frames a second", () => {
    const says = s => {
        const els = {}, $v = id => els[id] || (els[id] = { style: {} });
        const at = src.indexOf("  function show(s) {");
        vm.runInNewContext(`let state, filled = true;\n${src.slice(at, src.indexOf("  function say("))}\nshow(s);`, { $v, s: { found: true, running: true, watchers: 1, ...s } });
        return els.vpstate.textContent;
    };
    const sound = "Sound: 6.5 MHz, 16 ms late";
    assert.equal(says({ fps: 25, sound: null }), "Running: 25 FPS");
    assert.equal(says({ fps: 25, sound }), `Running: 25 FPS · ${sound}`);
    assert.equal(says({ fps: 25, sound, watchers: 0 }), `Running: 25 FPS · ${sound} (no panel showing it)`);
    assert.equal(says({ sound_only: true, sound: null }), "Running: only the sound");
    assert.equal(says({ sound_only: true, sound }), `Running · ${sound}`);
    assert.equal(says({ running: false, sound: null }), "Stopped");
});
