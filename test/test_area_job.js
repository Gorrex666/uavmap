// What the page says while an area or its outlines come in (node --test test/test_area_job.js).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const src = fs.readFileSync(path.join(__dirname, '..', 'static', 'app.js'), 'utf8');
const a = src.indexOf('function areaJobText('), b = src.indexOf('async function areaRefresh(');
assert.ok(a >= 0 && b > a);
const p = vm.createContext({ Math });
vm.runInContext(src.slice(a, b) + ';this.say = areaJobText;', p);
const say = more => p.say({ what: 'outlines', name: 'BA', unit: 'part', done: 0, total: 0, left: null, ...more });

test('progress of a download', () => {
  assert.equal(say({}), 'Building outlines of "BA"…');
  assert.equal(say({ unit: 'MB', done: 210, total: 650, left: 41 }), 'Building outlines of "BA": 210 of 650 MB, about 41 s left…');
  assert.equal(say({ done: 4, total: 40, left: 400 }), 'Building outlines of "BA": part 5 of 40, about 7 min left…');
  assert.equal(say({ done: 40, total: 40, left: 0 }), 'Building outlines of "BA": part 40 of 40…');
  assert.equal(say({ unit: 'save' }), 'Building outlines of "BA": saving…');
  assert.equal(say({ what: 'area', done: 1, total: 9 }), 'Downloading "BA": part 2 of 9…');
});
