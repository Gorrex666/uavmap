// Exercise the actual browser code with deferred requests, simple DOM controls and fake timers.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const src = fs.readFileSync(path.join(__dirname, '..', 'static', 'app.js'), 'utf8');
function part(start, end) {
  const a = src.indexOf(start), b = src.indexOf(end, a + 1);
  assert.ok(a >= 0 && b > a, start + ' through ' + end);
  return src.slice(a, b);
}
function page() {
  const elements = {}, inputs = [], noop = () => {};
  const el = () => ({ value: '', style: {}, setAttribute: noop, classList: { add: noop, toggle: noop },
    append: noop, remove: noop, click: noop, addEventListener(type, fn) { this[type] = fn; } });
  const $ = id => elements[id] ??= el();
  const ctx = vm.createContext({
    $, Date, performance, document: { body: el(), createElement(tag) {
      const e = el(); if (tag === 'input') inputs.push(e); return e;
    } }, inputs, Option: function(){}, Blob, URL: { createObjectURL: () => 'blob:test' },
    L: { DomEvent: { disableClickPropagation: noop, disableScrollPropagation: noop },
      popup: () => ({ setLatLng(){ return this; }, setContent(){ return this; }, openOn(){ return this; } }) },
    map: { distance: () => 110, fitBounds: noop, closePopup(){ this.close?.(); }, once(k, fn) { this.close = fn; } },
    M: null, EDIT: null, LOS: null, homeOverride: null, pendingHome: null, losMsg: '', busy: false, ticket: 0,
    losPill: { ticket: 0, state: 'idle' }, losPillStart(t){ ctx.losPill = {ticket:t,state:'wait'}; },
    losPillEnd(){ ctx.losPill.state='done'; }, losPillSet: noop, missionMenu: noop, homeInfo: noop,
    losEstTicket: 0, losEstTimer: null, onRoute: null, onGraph: null, armMark: null, wpPopupRefresh: null,
    trace: noop, TRACE: {editsPending: 0}, render: noop, updateEstimate: noop, reset: () => ctx.map.closePopup(),
    missionNo: 1, missionName: null, documentId: 1, selectionId: 0, flushPopup: null, editErrors: new Map(),
    clearTimeout: noop, setTimeout: noop, recheckDelayMs: 100, WP_CLR_WINDOW_M: 25, say: noop,
    editChain: Promise.resolve(), editTimer: null, wpDetails: () => [], wpMarkers: [], clrCol: noop
  });
  $('mode').value = 'auto';
  $('text').value = 'A';
  vm.runInContext([
    part('function homeAlt()', 'function homeInfo()'),
    part('function obsFor(', 'function source('),
    part('function staleHeights(', '// radio obstacle list'),
    part('function sameHome(', '// Each ray'),
    part('async function calcLos()', '// drop the old mission'),
    part('function beginDocument()', '// home: null'),
    part("$('saved').onchange =", "$('chart').onclick"),
    part('function absAlt(', 'function wpDetails()'),
    part('function editOp(', "map.on('dblclick'"),
    part("$('savemission').onclick", '// Poll the local overlay')
  ].join('\n'),ctx);
  ctx.unpackLos = x=>x;
  return ctx;
}

test('save flushes altitude and settings, then exports the committed document and selected reference', async () => {
  const p=page(), calls=[];
  p.M={home:40, wps:[{alt:60,p3:1,lat:1,lon:1,asl:100}], pts:[]};
  p.$('mode').value='rel'; p.missionNo=2;
  p.postJson=async (url,b)=>{calls.push({url,...b});return {mission:b.mission+'+',wps:[],problems:[],mode:'asl'};};
  p.wpPopup(p.M.wps,0,{getLatLng:()=>[1,1]});
  assert.equal(p.inputs[0].value,100);
  p.inputs[0].value='110'; p.inputs[0].input();
  p.inputs[1].value='4.25'; p.inputs[1].input();
  await p.$('savemission').onclick();
  assert.deepEqual(calls.map(c=>c.mission),['A','A+','A++']);
  assert.equal(calls[0].alt,70);
  assert.equal(calls[1].speed,'4.25');
  assert.equal(calls[2].alt_mode,'rel');
  assert.equal(calls[2].mission_no,2);
  assert.equal(calls[2].url,'/api/mission_export');
});

test('late and queued edits cannot overwrite another document', async () => {
  const p=page(); let resolve, count=0;
  p.postJson=()=>new Promise(r=>{resolve=r; count++;});
  const a=p.editOp({op:'alt',index:0,alt:70});
  await Promise.resolve();
  const b=p.editOp({op:'alt',index:0,alt:72});
  p.beginDocument();p.$('text').value='C';
  resolve({mission:'edited A',wps:[]});
  await Promise.all([a,b]);
  assert.equal(p.$('text').value,'C');
  assert.equal(count,1);
  assert.equal(p.TRACE.editsPending,0);
});

test('a rejected change prevents stale download and leaves the checked waypoint intact', async () => {
  const p=page(), calls=[];
  p.M={home:40,wps:[{alt:60,p3:1,lat:1,lon:1,asl:60}],pts:[]};
  p.postJson=async url=>{calls.push(url);throw Error('out of range');};
  p.wpPopup(p.M.wps,0,{getLatLng:()=>[1,1]});
  p.inputs[0].value='20001';p.inputs[0].input();
  await p.$('savemission').onclick();
  assert.deepEqual(calls,['/api/mission_edit']);
  assert.equal(p.M.wps[0].alt,60);
});

test('a successful settings edit cannot mask a failed altitude in the same save', async () => {
  const p=page(), calls=[];
  p.postJson=async (url,b)=>{
    calls.push(b.op);
    if (b.op==='alt') throw Error('altitude out of range');
    return {mission:'settings changed',wps:[]};
  };
  p.editOp({op:'alt',index:1,alt:20001});
  p.editOp({op:'set',index:1,speed:'4.5'});
  await p.$('savemission').onclick();
  assert.deepEqual(calls,['alt','set']);
  assert.equal(p.editErrors.get('alt/1'),'altitude out of range');
});

test('saved loads finish out of order and recalculate from the displayed home', async () => {
  const p=page(), pending={};
  const home={src:'set on map',lat:10,lon:20};
  p.request=url=>new Promise(resolve=>{pending[url.split('/').pop()]=resolve;});
  const list=p.$('saved');
  list.value='A';const first=list.onchange();
  list.value='B';const last=list.onchange();
  pending.B({text:'B',wps:[home],home_pt:home,home:40,home_alt:51});
  await last;
  pending.A({text:'A',wps:[home],home_pt:{...home,lat:4},home:30});
  await first;
  assert.equal(p.$('text').value,'B');
  let body;
  p.post=async (url,text,preset,h,alt)=>{
    body={h,alt};
    return {home_pt:h,info:{terrain_coverage:true,alt_margin:50,alt}};
  };
  await p.calcLos();
  assert.equal(body.h,home);
  assert.equal(body.alt.home_ground,40);
  assert.equal(body.alt.home_alt,51);
  assert.equal(p.$('losNow').style.display,'none');
  p.$('mode').value='rel'; p.losButton();
  assert.equal(p.$('losNow').style.display,'');
  assert.equal(p.matchingLos({home_pt:{...home,lat:3}},p.M),null);
  assert.equal(p.altBody({lat:0,lon:1}).home_ground,null);
});

test('missing local samples invalidate popup clearance, and known ground bounds the obstacle', () => {
  const p=page();
  const wps=[{lat:1,lon:1,asl:100},{lat:1.001,lon:1,asl:100}];
  p.M={wps,pts:[{leg:0,t:0,clr:null},{leg:0,t:.02,clr:50}]};
  assert.equal(p.wpClearance(wps,0,100),null);
  p.M.pts[0].clr=60;
  assert.equal(p.wpClearance(wps,0,100),50);
  assert.equal(p.obsFor({ground:3500,ob:3276.7,cov:0,city_h:null},'max'),3500);
});

test('replay restores the selected segment even for an already open file and ignores an older fetch', async () => {
  const p=page(), pending=[];
  Object.assign(p, { replayFile:null, replayNotice:'', rDragging:false, refreshRecordings:()=>{}, fmtT:String,
    fetch:()=>new Promise(resolve=>pending.push(m=>resolve({json:async()=>m}))), analyze:()=>{} });
  vm.runInContext(part('function replayShow(', 'async function replayCmd('),p);
  const show=file=>p.replayShow({settings:{source:'replay'},replay:{file,mission:true,marks:[],dur:2}});
  show('older.jsonl'); show('current.jsonl');
  pending[1]({mission:'A',mission_no:2});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(p.missionNo,2);
  pending[0]({mission:'B',mission_no:1});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(p.missionNo,2);
  assert.equal(p.$('text').value,'A');
});

test('chart search matches the first nearest sample on ties, duplicate positions and endpoints', () => {
  const p=page(), pts=[0,2,2,2,3,5,5].map(d=>({d}));
  for(let d=-1;d<=6;d+=.125){
    const ref=pts.reduce((a,b)=>Math.abs(b.d-d)<Math.abs(a.d-d)?b:a);
    assert.equal(p.nearestSample(pts,d),ref);
  }
});
