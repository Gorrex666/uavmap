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
      // as Leaflet: opening a popup closes the one open before (autoClose)
      popup: () => ({ options: {}, setLatLng(){ return this; }, setContent(){ return this; }, openOn(){ ctx.map.closePopup(); return this; },
        once(k, fn) { ctx.map.close = fn; } }) },
    map: { distance: () => 110, fitBounds: noop, closePopup(){ const f = this.close; this.close = null; f?.(); }, once(k, fn) { this.close = fn; } },
    M: null, EDIT: null, LOS: null, homeOverride: null, mapHome: null, lastUavHome: null, pendingHome: null, losMsg: '', busy: false, ticket: 0,
    uav: null, nextIdx: 0, autoNext: true, pinIdx: null, pinMoved: false, pinNear: null, pinNew: null, NEW: null, mapEmpty: false, unsaved: false, areaDrawing: false, scopeIdx: null, scopeDone: null, target: null, SCOPE_ON_M: 50, problem: () => null, live: noop,
    losOn: true, armMark: null, refreshSaved: noop, clearView(){ ctx.M = ctx.LOS = ctx.EDIT = null; },
    losPill: { ticket: 0, state: 'idle' }, losPillStart(t){ ctx.losPill = {ticket:t,state:'wait'}; },
    losPillEnd(){ ctx.losPill.state='done'; }, losPillSet: noop, missionMenu: noop, homeInfo: noop,
    losEstTicket: 0, losEstTimer: null, onRoute: null, onGraph: null, wpPopupRefresh: null,
    trace: noop, TRACE: {editsPending: 0}, render: noop, updateEstimate: noop, reset: () => ctx.map.closePopup(),
    missionNo: 1, missionName: null, documentId: 1, selectionId: 0, flushPopup: null, editErrors: new Map(),
    clearTimeout: noop, setTimeout: noop, recheckDelayMs: 100, WP_CLR_WINDOW_M: 25, said: [], say: (id, text) => { $(id).textContent = text; if (id === 'banner') ctx.said.push(text); },
    editChain: Promise.resolve(), editTimer: null, wpDetails: () => [], wpMarkers: [], clrCol: noop
  });
  $('mode').value = 'auto';
  $('text').value = 'A';
  vm.runInContext([
    part('function homeAlt()', 'function homeInfo()'),
    part('function obsFor(', 'function source('),
    part('function staleHeights(', '// radio obstacle list'),
    part('function sameHome(', '// A line of sight as the app keeps it'),
    part('async function calcLos()', '// drop the old mission'),
    part('function beginDocument()', '// home: null'),
    part('function uavHome()', '// line of sight progress at the top left'),
    part('function followUavHome()', 'let armMark'),
    part('function wrongHomeHeight(', "$('chart').onclick"),
    part('function liveWps()', '// a new route check of the same mission'),
    part('function unpin()', '// automatic: on to the next'),
    part('function pinWp(', 'function wpDistances('),
    part('function holdIfFlying(', '// INAV flies fly-by-home'),
    part('function absAlt(', 'function wpDetails()'),
    part('function putAtHome(', "map.on('dblclick'"),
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

test('a waypoint popup opened over another keeps its clearance updates and its typed values', async () => {
  const p=page(), calls=[];
  p.M={home:40, wps:[{alt:60,p3:1,lat:1,lon:1,asl:100},{alt:70,p3:1,lat:1.001,lon:1,asl:110}], pts:[]};
  p.postJson=async (url,b)=>{calls.push({url,...b});return {mission:b.mission+'+',wps:[],problems:[],mode:'asl'};};
  p.wpPopup(p.M.wps,0,{getLatLng:()=>[1,1]});
  const first=p.wpPopupRefresh;
  p.wpPopup(p.M.wps,1,{getLatLng:()=>[1.001,1]});   // another waypoint clicked: Leaflet closes the first popup
  assert.ok(p.wpPopupRefresh && p.wpPopupRefresh!==first, 'the second popup is told of the new check');
  const alt=p.inputs.at(-3); alt.value='130'; alt.input();   // the second popup's altitude
  await p.$('savemission').onclick();
  assert.equal(calls[0].op,'alt');   // what was being typed goes in before Save
  assert.equal(calls[0].index,1);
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
  assert.match(p.said.at(-1),/^WP2 was not changed: altitude out of range\. Correct it, or press Save again/);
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
  Object.assign(p, { replayFile:null, replayOpened:null, replayNotice:'', rDragging:false, refreshRecordings:()=>{}, fmtT:String,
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

test('the source switched away from a replay and back does not open its mission again over the changes', async () => {
  const p=page(), pending=[];
  Object.assign(p, { replayFile:null, replayOpened:null, replayNotice:'', rDragging:false, refreshRecordings:()=>{}, fmtT:String,
    fetch:()=>new Promise(resolve=>pending.push(m=>resolve({json:async()=>m}))), analyze:()=>{} });
  vm.runInContext(part('function replayShow(', 'async function replayCmd('),p);
  const show=(file,source='replay')=>p.replayShow({settings:{source},replay:{file,mission:true,marks:[],dur:2}});
  show('flight.jsonl');
  pending[0]({mission:'A',mission_no:1});
  await new Promise(resolve=>setImmediate(resolve));
  p.$('text').value='A, changed';   // edited meanwhile
  show('flight.jsonl','radio'); show('flight.jsonl');
  assert.equal(pending.length,1);
  assert.equal(p.$('text').value,'A, changed');
  show('other.jsonl');   // another recording chosen: its mission
  pending[1]({mission:'B',mission_no:1});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(p.$('text').value,'B');
});

test('chart search matches the first nearest sample on ties, duplicate positions and endpoints', () => {
  const p=page(), pts=[0,2,2,2,3,5,5].map(d=>({d}));
  for(let d=-1;d<=6;d+=.125){
    const ref=pts.reduce((a,b)=>Math.abs(b.d-d)<Math.abs(a.d-d)?b:a);
    assert.equal(p.nearestSample(pts,d),ref);
  }
});

// ---- 0.579 ----
const alike = x => JSON.parse(JSON.stringify(x));   // objects of the page's own context

test('a refused delete, move or insert never blocks Save; a refused typed value stops it once', async () => {
  const p=page(), calls=[]; let refuse='delete';
  p.M={home:40,homePt:{src:'WP1',lat:1,lon:1},wps:[{alt:60,p3:1,lat:1,lon:1,asl:60}],pts:[]};
  p.postJson=async (url,b)=>{
    calls.push(b.op||'export');
    if (b.op===refuse) throw Error('a JUMP goes to this waypoint (1)');
    return {mission:b.mission,wps:[],problems:[],mode:'asl'};
  };
  for (refuse of ['delete','move','insert','add']) {
    calls.length=0;
    await p.editOp({op:refuse,index:0});
    assert.match(p.said.at(-1),/^Edit not applied/);
    await p.$('savemission').onclick();
    assert.deepEqual(calls,[refuse,'export'],refuse);
  }
  refuse='alt'; calls.length=0;
  await p.editOp({op:'alt',index:0,alt:20001});
  await p.$('savemission').onclick();
  assert.deepEqual(calls,['alt']);              // stopped, with the reason
  await p.$('savemission').onclick();
  assert.deepEqual(calls,['alt','export']);     // pressed again: the mission as the map shows it
});

test('a refused value still in the open box is tried again, and going back to the old one clears it', async () => {
  const p=page(), calls=[];
  p.M={home:40,homePt:{src:'WP1',lat:1,lon:1},wps:[{alt:60,p3:1,lat:1,lon:1,asl:60}],pts:[]};
  p.postJson=async (url,b)=>{ calls.push(b.op||'export'); if (b.op) throw Error('out of range'); return {mission:b.mission,wps:[],problems:[],mode:'asl'}; };
  p.wpPopup(p.M.wps,0,{getLatLng:()=>[1,1]});
  p.inputs[0].value='20001';p.inputs[0].input();
  await p.$('savemission').onclick();
  await p.$('savemission').onclick();
  assert.deepEqual(calls,['alt','alt']);        // never saved while the box shows something else
  p.inputs[0].value='60';p.inputs[0].input();
  await p.$('savemission').onclick();
  assert.deepEqual(calls,['alt','alt','export']);
});

// every analyze() request of the page: [url, home sent, heights sent]
function recordRequests(p) {
  const sent=[];
  p.post=async (url,text,preset,home,extra)=>{ sent.push(alike({url,home:home??null,...extra})); return new Promise(()=>{}); };
  return sent;
}

test('the altitude of a waypoint is never sent as the home height', async () => {
  const p=page(), sent=recordRequests(p);
  const wps=[{lat:1,lon:1,alt:90,p3:0},{lat:1.01,lon:1,alt:90,p3:0}];
  p.M={home:20,homePt:{src:'WP1',lat:1,lon:1},wps,pts:[]};
  for (const first of [{lat:1.002,lon:1,alt:90,p3:0}, wps[1]]) {   // WP1 moved; WP1 deleted or one added before it
    sent.length=0; p.EDIT={wps:[first,wps[1]]};
    p.analyze(true,'edit');
    assert.deepEqual(sent.map(s=>s.url),['/api/los','/api/analyze']);
    sent.forEach(s=>{ assert.equal(s.home_alt,null); assert.equal(s.home_ground,null); assert.equal(s.home,null); });
  }
  // home still where it was: the height typed for it stays
  sent.length=0; p.$('home').value='33.5'; p.EDIT={wps};
  p.analyze(true,'edit');
  sent.forEach(s=>{ assert.equal(s.home_alt,33.5); assert.equal(s.home_ground,20); });
});

test('a home set on the map stays for the next mission file and for replays; a saved check brings its own', async () => {
  const p=page(), sent=recordRequests(p);
  const set={src:'set on map',lat:5,lon:6,alt:31};
  p.homeOverride=p.mapHome=set;
  p.$('file').files=[{name:'b.mission',text:async()=>'B'}];
  await p.$('file').onchange();
  assert.deepEqual(sent.map(s=>[s.home.lat,s.home.src,s.home_alt]),[[5,'set on map',31],[5,'set on map',31]]);
  // a saved check from somewhere else: its own home, also for its edits ...
  const old={src:'set on map',lat:10,lon:20};
  p.request=async()=>({text:'S',wps:[{lat:10,lon:20,alt:50}],home_pt:old,home:12,home_alt:14,alt_mode:'auto'});
  p.$('saved').value='s'; await p.$('saved').onchange();
  assert.equal(p.homeOverride.lat,10);
  // ... but not for the next file, which gets the one set on the map again
  sent.length=0; await p.$('file').onchange();
  assert.equal(sent[0].home.lat,5);
});

test('a mission opened after arming gets the arm point; a home set on the map still wins', async () => {
  const p=page(), sent=recordRequests(p);
  p.$('follow').checked=true;
  p.map.distance=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1])*111000;
  p.uav={connected:true,home_lat:10.01,home_lon:20};
  p.L.circleMarker=()=>({setLatLng(){return this;},bindTooltip(){return this;},addTo(){return this;},remove(){}});
  const saved={text:'S',wps:[{lat:10,lon:20,alt:50}],home_pt:{src:'set on map',lat:10,lon:20},home:12};
  p.request=async()=>alike(saved);
  p.followUavHome();                       // armed, no mission open yet
  p.$('saved').value='s'; await p.$('saved').onchange();
  p.followUavHome();                       // the next telemetry message
  assert.deepEqual([...new Set(sent.map(s=>s.home.src+s.home.lat))],['UAV arm point10.01']);
  // the same arm point and another saved mission: looked at again
  sent.length=0; await p.$('saved').onchange(); p.busy=false; p.followUavHome();
  assert.equal(sent[0].home.src,'UAV arm point');
  sent.length=0; p.mapHome={src:'set on map',lat:10.5,lon:20,alt:null};
  p.$('file').files=[{name:'b.mission',text:async()=>'B'}];
  await p.$('file').onchange();
  assert.equal(sent[0].home.lat,10.5);
});

test('a check saved by 0.578 with a waypoint altitude as home height is not trusted', async () => {
  const p=page();
  const check=v=>({text:'S',result_version:v,wps:[{lat:1,lon:1,alt:90},{lat:2,lon:1,alt:80}],home_pt:{src:'WP1',lat:1,lon:1},home:20,
    home_alt:null,alt_mode:'auto',has_los:true});
  const los={home_pt:{lat:1,lon:1},info:{terrain_coverage:true,alt:{home_alt:90,alt_mode:'rel'}}};
  let broken=false;
  const open=async m=>{
    p.request=async url=>{ if (!url.startsWith('/api/mission_los/')) return m; if (broken) throw Error('damaged'); return los; };
    p.$('saved').value='s'; await p.$('saved').onchange();
  };
  await open(check(6));
  assert.equal(p.LOS,null); assert.equal(p.$('home').value,''); assert.match(p.losMsg,/0\.578/);
  await open(check(7));                    // the heights of the line of sight saved with the check come back
  assert.ok(p.LOS); assert.equal(p.$('home').value,'90'); assert.equal(p.$('mode').value,'rel');
  broken=true; await open(check(7));       // its file cannot be read: the route check still opens, without it
  assert.equal(p.LOS,null); assert.ok(p.M); assert.match(p.losMsg,/No saved line of sight/);
});

test('on a JUMP route the card holds the waypoint that was moved, at the right visit', () => {
  const p=page();
  const file=[0,1,2,3].map(i=>({lat:i,lon:0,alt:50+i}));
  const path=[0,1,2,0,1,2,3].map(i=>({...file[i],wp_index:i}));
  p.uav={lat:3,lon:0}; p.map.distance=()=>10;
  Object.assign(p,{M:{wps:path,edit_wps:file}, nextIdx:6});
  p.holdIfFlying(3,{lat:3,lng:0}); assert.equal(p.pinIdx,6);        // was 3: WP1 again
  p.pinIdx=null; p.nextIdx=3; p.holdIfFlying(1,{lat:1,lng:0}); assert.equal(p.pinIdx,4);   // second lap
  p.EDIT={wps:file.map(w=>({...w,lat:w.lat+.5}))};
  assert.deepEqual(alike(p.liveWps().map(w=>w.lat)),[.5,1.5,2.5,.5,1.5,2.5,3.5]);
  p.M={wps:path.slice(0,6),edit_wps:file}; p.pinIdx=null;            // behind an endless JUMP: never flown
  p.holdIfFlying(3,{lat:3,lng:0}); assert.equal(p.pinIdx,null);
  p.M={wps:file}; p.EDIT=null; p.holdIfFlying(2,{lat:2,lng:0}); assert.equal(p.pinIdx,2);   // no JUMP
});

test('edited fly-by-home waypoints are drawn at home', () => {
  const p=page(), wps=()=>[{lat:1,lon:1},{lat:0,lon:0,at_home:true}];
  p.M={homePt:{src:'set on map',lat:7,lon:8}};
  assert.deepEqual(alike(p.putAtHome(wps())[1]),{lat:7,lon:8,at_home:true});
  p.M={homePt:{src:'WP1',lat:7,lon:8}};
  assert.deepEqual(alike(p.putAtHome(wps())[1]),{lat:1,lon:1,at_home:true});   // WP1 is home: where it is now
});

test('line of sight switched on while the route check runs is worked out after it', async () => {
  const p=page(), urls=[]; let reply;
  p.losOn=false; p.wpDragging=false; p.calcLos=()=>urls.push('calcLos');
  p.post=(url)=>{ urls.push(url); return new Promise(r=>{reply=r;}); };
  const run=p.analyze(false);
  p.losOn=true;
  reply({wps:[{lat:1,lon:1,alt:5}],home:3,home_pt:{src:'WP1',lat:1,lon:1}});
  await run;
  assert.deepEqual(urls,['/api/analyze','calcLos']);
});

test('‹ and › open the waypoint before and after, with what was typed, and stop at both ends', async () => {
  const p=page(), buttons=[], slid=[];
  const wp=(lat,alt)=>({alt,p3:1,lat,lon:1,asl:alt});
  p.M={home:40,homePt:{src:'WP1',lat:1,lon:1},wps:[wp(1,60),wp(2,70),wp(3,80)],pts:[]};
  p.wpMarkers=[0,1,2].map(i=>({getLatLng:()=>[i,i]}));
  p.map.latLngToContainerPoint=ll=>({x:ll[0]*100,subtract(q){return {x:this.x-q.x,y:0};}});
  p.map.getSize=()=>({x:800,y:600}); p.map.panBy=(by,o)=>slid.push([by.x,o.animate]);
  const make=p.document.createElement;
  p.document.createElement=tag=>{const e=make(tag); if (tag==='button') buttons.push(e); return e;};
  p.postJson=async (url,b)=>({mission:b.mission+'+',wps:(p.EDIT?p.EDIT.wps:p.M.wps).map((w,i)=>i===b.index?{...w,alt:b.alt}:{...w})});
  const button=title=>buttons.findLast(b=>b.title===title);
  const alt=()=>p.inputs.findLast(e=>e.type==='number'&&e.step==='1'&&!e.min);
  p.wpPopup(p.M.wps,0,p.wpMarkers[0]);
  assert.equal(button('This is the first waypoint').disabled,true);
  alt().value='95'; alt().input();
  await button('Go to waypoint 2').onclick();
  assert.equal(alt().value,70);
  assert.equal(p.$('text').value,'A+');             // the typed altitude went in first
  await button('Go to waypoint 1').onclick();
  assert.equal(alt().value,95);
  await button('Go to waypoint 2').onclick(); await button('Go to waypoint 3').onclick();
  assert.equal(alt().value,80);
  assert.equal(button('This is the last waypoint').disabled,true);
  assert.deepEqual(slid,[[100,true],[-100,true],[100,true],[100,true]]);   // the map moves, not the popup
  // another mission opened meanwhile: nothing pops up over it
  const before=p.inputs.length, go=button('Go to waypoint 2').onclick(); p.beginDocument(); await go;
  assert.equal(p.inputs.length,before);
});

// ---- a mission started on the map ----
const ll=(lat,lng)=>({lat,lng,wrap(){return this;}});
function emptyPage(ground) {   // ground: 'lat,lon' -> m ASL, or null
  const p=page(), sent=[], timers=[];
  p.$('text').value=''; p.mapEmpty=true; p.wpMarkers=[{getLatLng:()=>[1,1]}];
  p.map.distance=([a,b],[c,d])=>Math.hypot(a-c,b-d)*1e5;
  p.request=async url=>{const q=new URLSearchParams(url.split('?')[1]); return {ground:ground[`${+q.get('lat')},${+q.get('lon')}`]??null};};
  p.setTimeout=(f,ms)=>{timers.push(ms); return timers.length;};
  p.postJson=async (url,b)=>{
    sent.push(b);
    const wps=b.op==='new'?[{lat:b.lat,lon:b.lon,alt:b.alt,p3:+(b.alt_mode==='asl')}]
      : b.op==='add'?[...p.EDIT.wps,{lat:b.lat,lon:b.lon,alt:p.EDIT.wps.at(-1).alt,p3:0}]
      : b.op==='delete'?(p.EDIT||p.M).wps.filter((_,i)=>i!==b.index):p.EDIT.wps;
    return {mission:'file'+sent.length,wps};
  };
  return Object.assign(p,{sent,timers});
}
const altBox=p=>p.inputs.findLast(e=>e.step==='1'&&!e.min);

test('double click on the empty map: WP1 100 m above the ground, its box in m ASL, no check yet', async () => {
  const p=emptyPage({'1,2':8.6});
  await p.addHere(ll(1,2));
  assert.deepEqual(p.sent.map(s=>[s.op,s.alt,s.alt_mode]),[['new',100,'rel']]);
  assert.equal(p.mapEmpty,false); assert.equal(p.unsaved,true); assert.equal(p.missionNo,1);
  assert.equal(altBox(p).value,109);                       // 8.6 + 100
  assert.ok(!p.timers.includes(p.recheckDelayMs));         // one waypoint is no route
  await p.$('savemission').onclick();
  assert.equal(p.sent.length,1); assert.match(p.said.at(-1),/at least 2 waypoints/);
  await p.addHere(ll(1.01,2));
  assert.equal(p.sent[1].op,'add'); assert.ok(p.timers.includes(p.recheckDelayMs));
});

test('no ground height known: the altitude is shown and changed above home', async () => {
  const p=emptyPage({});
  await p.addHere(ll(1,2));
  assert.equal(altBox(p).value,100);
  altBox(p).value='80'; altBox(p).input();
  p.flushPopup(); await p.editChain;
  assert.deepEqual([p.sent[1].op,p.sent[1].alt],['alt',80]);
});

test('home set elsewhere: the altitude in the file makes up for the different ground', async () => {
  const p=emptyPage({'1,2':30,'1.1,2':12});
  p.mapHome={lat:1.1,lon:2,src:'set on map',alt:null};
  await p.addHere(ll(1,2));
  assert.equal(p.sent[0].alt,118);                         // 30 + 100 - 12
  assert.equal(altBox(p).value,130);
});

test('ASL mode: ground + 100, and refused where the ground is not known', async () => {
  const p=emptyPage({'1,2':30});
  p.$('mode').value='asl';
  await p.addHere(ll(1,2));
  assert.deepEqual([p.sent[0].alt,p.sent[0].alt_mode],[130,'asl']);
  const q=emptyPage({});
  q.$('mode').value='asl';
  await q.addHere(ll(1,2));
  assert.equal(q.sent.length,0); assert.equal(q.mapEmpty,true); assert.equal(q.NEW,null);
  assert.match(q.said.at(-1),/ground height here is not known/);
});

test('the second double click does not get lost while WP1 is on its way; another file opened meanwhile wins', async () => {
  const p=emptyPage({'1,2':30});
  p.$('mode').value='asl';                                 // waits for the ground
  await Promise.all([p.addHere(ll(1,2)),p.addHere(ll(1.01,2))]);
  assert.deepEqual(p.sent.map(s=>s.op),['new','add']);
  const q=emptyPage({'1,2':30});
  q.$('mode').value='asl';
  const a=q.addHere(ll(1,2)); q.beginDocument(); q.$('text').value='other'; await a;
  assert.equal(q.sent.length,0); assert.equal(q.$('text').value,'other'); assert.equal(q.NEW,null);
});

test('a new mission can go back to one waypoint; a file that was opened cannot', async () => {
  const p=emptyPage({'1,2':30});
  await p.addHere(ll(1,2)); await p.addHere(ll(1.01,2));
  Object.assign(p,{M:{wps:p.EDIT.wps,pts:[],home:30,homePt:{lat:1,lon:2,src:'WP1'}},EDIT:null});   // checked
  await p.editOp({op:'delete',index:1,to_one:true});
  assert.equal(p.M,null); assert.equal(p.EDIT.wps.length,1); assert.equal(p.NEW.ground,30);
  assert.equal(p.homeGround(),30);
});

test('not checked yet and a file that could not be checked: double click leaves it alone', async () => {
  const p=emptyPage({}); p.mapEmpty=false; p.$('text').value='a file';
  await p.addHere(ll(1,2));
  assert.equal(p.sent.length,0); assert.equal(p.$('text').value,'a file');
});

test('a waypoint held still is not taken from the mouse; a drag whose end never came is ended, and its line goes', () => {
  const on = {}, removed = [];
  let now = 0, traced = 0;
  const ctx = vm.createContext({ performance: { now: () => now }, trace: () => { traced++; },
    addEventListener: (k, fn) => { on[k] = fn; } });
  vm.runInContext('let wpDragging = false, lastDragEvent = -1e9;\n'
    + part('let dragWaiters = [], dragLine = null;', 'let recheckDelayMs')
    + '\nthis.t = { unstick, dragEnded, start(line) { wpDragging = true; lastDragEvent = 0; dragLine = line; }, get dragging() { return wpDragging; } };', ctx);
  const t = ctx.t, line = () => ({ remove() { removed.push(this); } });
  t.start(line());
  on.pointerdown({ pointerId: 1 });
  now = 60000;
  assert.equal(t.unstick('watchdog'), false);                      // held still for a minute: still dragged
  on.pointermove({ pointerId: 1, buttons: 1 });
  assert.equal(t.unstick('watchdog'), false);
  on.pointermove({ pointerId: 1, buttons: 0 });                    // let go outside the window
  let ended = false;
  t.dragEnded().then(() => { ended = true; });
  assert.equal(t.unstick('watchdog'), true);
  assert.equal(t.dragging, false);
  assert.equal(removed.length, 1);                                 // the thin legs do not stay on the map
  assert.equal(traced, 1);
  t.start(line()); now = 5000;
  on.pointerdown({ pointerId: 2 }); on.pointerup({ pointerId: 2 });
  assert.equal(t.unstick('render'), false);                        // let go 5 s after the last move: not yet
  now = 10001;
  assert.equal(t.unstick('render'), true);
  t.start(line()); now = 20000;
  on.pointerdown({ pointerId: 3 }); on.blur();                     // the window lost the focus
  assert.equal(t.unstick('watchdog'), true);
  return Promise.resolve().then(() => assert.ok(ended));
});

test('a building file that could not be sent gives the buttons back', () => {
  for (const end of ['load', 'error', 'abort']) {
    const p = page(), sent = [];
    p.XMLHttpRequest = function () {
      Object.assign(this, { upload: {}, status: 500, responseText: '{"error":"bad file"}', open() {}, setRequestHeader() {},
        send(f) { sent.push(this); } });
    };
    p.bldShowForm = () => assert.fail('no form');
    p.$('bldfile').files = [{ name: 'a.zip', size: 10 }];
    vm.runInContext(part("$('bldfile').onchange = () => {", '// what the file holds'), p);
    p.$('bldfile').onchange();
    assert.equal(p.$('bldimp').disabled, true);
    const x = sent[0];
    x.upload.onprogress({ loaded: 5, total: 0 });
    assert.equal(p.$('bldjob').textContent, 'Sending a.zip: 50 %');
    x['on' + end](); x.onloadend();
    assert.deepEqual([p.$('bldimp').disabled, p.$('bldrm').disabled], [false, false], end);
    assert.match(p.$('bldjob').textContent, /^Not imported: /);
  }
});
