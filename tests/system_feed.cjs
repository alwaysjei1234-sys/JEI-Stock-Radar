const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const html=fs.readFileSync('remote/index.html','utf8');
const code=html.slice(html.indexOf('let systemFetchPending=false;'),html.indexOf('function checkUpdate(){'));
const offline=fs.readFileSync('app/src/main/assets/index.html','utf8');
// Run the shipped minute timer and renderer while every network poll stalls.
// The trust predicate alone is insufficient if the already-painted UI survives
// the ten-minute boundary or midnight without another successful response.
for(const source of [html,offline])for(const close of [false,true]){
 let clock=Date.parse(close?'2026-12-14T23:59:00+08:00':'2026-12-14T10:00:00+08:00');
 class ClockDate extends Date {constructor(...args){super(...(args.length?args:[clock]))}static now(){return clock}}
 const nodes={},intervals=new Map();
 const render=source.slice(source.indexOf('function renderSystem(){'),source.indexOf('\nfunction freshPartialQuotes('));
 const trust=source.slice(source.indexOf('function isTrustedFeed('),source.indexOf('function syncScreenSectors('));
 const gate=source.slice(source.indexOf('function updateFeedGate(){'),source.indexOf('function renderUpdateStamp(){'));
 const priority=source.slice(source.indexOf('function renderPriority(){'),source.indexOf('function clamp(',source.indexOf('function renderPriority(){')));
 const init=source.slice(source.indexOf('function init(){'),source.indexOf("document.addEventListener('visibilitychange'"));
 const sandbox={Date:ClockDate,Intl,document:{visibilityState:'visible'},UI_VERSION:'fixture',
  $:id=>nodes[id]??={textContent:'',innerHTML:'',className:'',style:{},classList:{toggle(){}}},
  riskEmoji:()=>'',escapeMarketText:x=>String(x??''),nativeOk:()=>false,
  setInterval(fn,ms){intervals.set(ms,fn);return ms},clearInterval(){},
  tradingWindow:()=>!close,refreshSystem(){},refreshMarket(){},refreshAll(){},checkUpdate(){},restoreCloseSnapshot(){}};
 for(const name of ['loadScreenPrefs','importAiSetupFromHash','loadHoldAlertSettings','loadHoldings','initChat','loadAiCloud'])sandbox[name]=()=>{};
 for(const match of render.matchAll(/\b((?:render|update)\w+)\(/g)){
  if(!['renderSystem','updateFeedFreshness','updateFeedGate','renderPriority'].includes(match[1]))sandbox[match[1]]=()=>{};
 }
 vm.createContext(sandbox);
 const feed={updated_at:close?'2026-12-14 16:07':'2026-12-14 10:00',data_date:'2026-12-14',
  risk:{as_of:'2026-12-14',score:68,label:'fixture risk',cash:'50%',reasons:[]},
  market:{mode:close?'今日收盤':'盤中即時',stale:false,live_valid:!close,close_count:1954,live_count:1000},
  priority:[{title:'CURRENT SIGNAL',note:'fixture',action:'research'}]};
 vm.runInContext('let system='+JSON.stringify(feed)+';let refreshTimer,systemTimer;'+trust+render+gate+priority+init+
  ';globalThis.clockTest={paint:renderSystem,trusted:()=>isTrustedFeed(),current:()=>JSON.stringify(system)};init();',sandbox);
 sandbox.clockTest.paint();
 assert.equal(sandbox.clockTest.trusted(),true);
 assert.equal(nodes.riskScore.textContent,'68/100');
 assert.match(nodes.priorityList.innerHTML,/CURRENT SIGNAL/);
 const before=sandbox.clockTest.current();
 clock=Date.parse(close?'2026-12-15T00:01:00+08:00':'2026-12-14T10:11:00+08:00');
 assert.equal(sandbox.clockTest.trusted(),false,'the underlying clock guard already rejects the old snapshot');
 intervals.get(60000)();
 assert.doesNotMatch(nodes.priorityList.innerHTML,/CURRENT SIGNAL/,'minute timer must remove expired current signals even when fetching never completes');
 assert.match(nodes.feedGate.textContent,close?/前次官方收盤/:/買賣分級暫停/);
 assert.match(nodes.feedFreshness.textContent,close?/非今日資料/:/暫停選股/);
 if(close){assert.match(nodes.riskTitle.textContent,/前次收盤/);assert.match(nodes.cashLevel.textContent,/前次收盤/)}
 else {assert.equal(nodes.riskScore.textContent,'--');assert.equal(nodes.cashLevel.textContent,'--')}
 assert.equal(sandbox.clockTest.current(),before,'clock expiry must not rewrite original source timestamps or data');
}
console.log('PASS minute clock expiry and midnight rollover repaint browser and packaged UI without a successful poll');
assert.equal(offline.slice(offline.indexOf('let systemFetchPending=false;'),offline.indexOf('function checkUpdate(){')),code,'packaged Android fallback must use the same recovery logic');
const fixture={updated_at:'2026-11-03 16:31',data_date:'2026-11-03',market:{mode:'最近收盤',actionable:false},holdings:{private:'must be stripped'}};
const elements={};let calls=[],timers=new Map(),timerId=0,renderCount=0;
class FixtureDate extends Date {constructor(...a){super(...(a.length?a:['2026-11-03T16:32:00+08:00']))}static now(){return Date.parse('2026-11-03T16:32:00+08:00')}}
const ctx={AbortController,Date:FixtureDate,Promise,JEI_PRIVATE_APP:false,nativeOk:()=>false,
 $:id=>elements[id]??=( {textContent:'',classList:{add(){}}} ),
 seedMarketFromSystem(){},renderSystem(){renderCount++},showFeedStatus(){},
 setTimeout(fn,ms){const id=++timerId;timers.set(id,{fn,ms});return id},clearTimeout(id){timers.delete(id)},
 fetch:async url=>{calls.push(url);return {ok:true,json:async()=>structuredClone(fixture)}}};
vm.createContext(ctx);
vm.runInContext('let system={sentinel:true};'+code+';globalThis.api={refresh:refreshSystem,pending:()=>systemFetchPending,current:()=>system,set:f=>system=f};',ctx);
const flush=async()=>{for(let i=0;i<12;i++)await Promise.resolve()};
// Execute the shipped renderer: an invalid nested field must be rejected
// before it can replace the displayed feed or enter the close cache.
(async()=>{
 for(const source of [html,offline]){
  const loader=source.slice(source.indexOf('let systemFetchPending=false;'),source.indexOf('function checkUpdate(){'));
  const render=source.slice(source.indexOf('function renderSystem(){'),source.indexOf('\nfunction freshPartialQuotes('));
  const nodes={},cached=[],requests=[];
  const good={...fixture,risk:{label:'usable risk',reasons:['valid reason']},holdings:{}};
  const bad={...good,risk:{label:'broken candidate',reasons:'invalid non-array'}};
  const sandbox={AbortController,Date:FixtureDate,Promise,cached,JEI_PRIVATE_APP:false,nativeOk:()=>false,
   $:id=>nodes[id]??={textContent:'',className:'',classList:{add(){}}},
   riskEmoji:()=>'',isTrustedFeed:()=>true,isRecentCloseObservation:()=>false,
   seedMarketFromSystem(){},showFeedStatus(){},setTimeout,clearTimeout,
   fetch:async url=>{requests.push(url);return {ok:true,json:async()=>structuredClone(url.startsWith('/')?bad:good)}}};
  for(const name of render.matchAll(/\b((?:render|update)\w+)\(/g))if(name[1]!=='renderSystem')sandbox[name[1]]=()=>{};
  vm.createContext(sandbox);
  vm.runInContext('let system={};'+loader+'\n'+render+';saveCloseSnapshot=f=>cached.push(f.risk.label);globalThis.test={refresh:refreshSystem,current:()=>system,pending:()=>systemFetchPending};',sandbox);
  await sandbox.test.refresh();
  assert.equal(requests.length,2,'nested render failure must select the valid backup');
  assert.equal(sandbox.test.current().risk.label,'usable risk');
  assert.deepEqual(cached,['usable risk'],'broken candidate must never be persisted');
  assert.match(nodes.riskTitle.textContent,/usable risk/);
  assert.equal(sandbox.test.pending(),false);
  const retained=sandbox.test.current();
  sandbox.fetch=async()=>({ok:true,json:async()=>structuredClone(bad)});
  await sandbox.test.refresh();
  assert.equal(sandbox.test.current(),retained,'two malformed sources must preserve displayed data');
  assert.deepEqual(cached,['usable risk'],'two malformed sources must preserve persisted data');
  assert.equal(sandbox.test.pending(),false);
  for(const reasons of [undefined,null,[],['valid reason']]){
   const valid={...good,risk:{...good.risk,reasons}};
   sandbox.fetch=async()=>({ok:true,json:async()=>structuredClone(valid)});
   await sandbox.test.refresh();
   assert.equal(sandbox.test.current().risk.label,'usable risk');
   assert.match(nodes.sysStatus.textContent,/已取得/,'legacy missing/null and valid arrays remain compatible');
  }
 }
 console.log('PASS malformed risk reasons cannot replace browser/Android data or close cache');
})().catch(e=>{console.error(e);process.exitCode=1});
(async()=>{
 for(const source of [html,offline])for(const priority of ["invalid non-array",{length:1},[null],[true],[[]]]){
  const loader=source.slice(source.indexOf('let systemFetchPending=false;'),source.indexOf('function checkUpdate(){'));
  const render=source.slice(source.indexOf('function renderSystem(){'),source.indexOf('\nfunction freshPartialQuotes('));
  const nodes={},cached=[],requests=[];
  const good={...fixture,risk:{label:'usable risk',reasons:['valid reason']},priority:[{title:'usable priority',note:'research only',action:'watch'}],holdings:{}};
  const bad={...good,risk:{...good.risk,label:'broken candidate'},priority};
  const sandbox={AbortController,Date:FixtureDate,Promise,cached,JEI_PRIVATE_APP:false,nativeOk:()=>false,
   $:id=>nodes[id]??={textContent:'',className:'',classList:{add(){}}},
   escapeMarketText:x=>String(x??''),riskEmoji:()=>'',isTrustedFeed:()=>true,isRecentCloseObservation:()=>false,
   seedMarketFromSystem(){},showFeedStatus(){},setTimeout,clearTimeout,
   fetch:async url=>{requests.push(url);return {ok:true,json:async()=>structuredClone(url.startsWith('/')?bad:good)}}};
  for(const name of render.matchAll(/\b((?:render|update)\w+)\(/g))if(name[1]!=='renderSystem')sandbox[name[1]]=()=>{};
  const priorityRenderer=source.slice(source.indexOf('function renderPriority(){'),source.indexOf('function clamp(',source.indexOf('function renderPriority(){')));
  vm.createContext(sandbox);
  vm.runInContext('let system={};'+loader+'\n'+render+'\n'+priorityRenderer+';saveCloseSnapshot=f=>cached.push(f.risk.label);globalThis.test={refresh:refreshSystem,current:()=>system,pending:()=>systemFetchPending};',sandbox);
  await sandbox.test.refresh();
  assert.equal(requests.length,2,'nested render failure must select the valid backup');
  assert.equal(sandbox.test.current().risk.label,'usable risk');
  assert.deepEqual(cached,['usable risk'],'broken candidate must never be persisted');
  assert.match(nodes.riskTitle.textContent,/usable risk/);
  assert.equal(sandbox.test.pending(),false);
  const retained=sandbox.test.current();
  sandbox.fetch=async()=>({ok:true,json:async()=>structuredClone(bad)});
  await sandbox.test.refresh();
  assert.equal(sandbox.test.current(),retained,'two malformed sources must preserve displayed data');
  assert.deepEqual(cached,['usable risk'],'two malformed sources must preserve persisted data');
  assert.equal(sandbox.test.pending(),false);
  for(const priority of [undefined,null,[],[{title:'legacy valid',note:'research',action:'watch'}]]){
   const valid={...good,priority};
   sandbox.fetch=async()=>({ok:true,json:async()=>structuredClone(valid)});
   await sandbox.test.refresh();
   assert.equal(sandbox.test.current().risk.label,'usable risk');
   assert.match(nodes.sysStatus.textContent,/已取得/,'legacy missing/null and valid arrays remain compatible');
  }
 }
 console.log('PASS malformed priority cannot replace browser/Android data or close cache');
})().catch(e=>{console.error(e);process.exitCode=1});
// The Android bridge bypasses refreshSystem's browser request selection.
// Replay its actual callback against already displayed data, for both assets.
for(const source of [html,offline]){
 const bridge=source.slice(source.indexOf('window.JEI_NATIVE={'),source.indexOf('function init()',source.indexOf('window.JEI_NATIVE={')));
 class NativeDate extends Date {static now(){return Date.parse('2026-12-04T18:00:00+08:00')}}
 const labels={},saved=[];
 const sandbox={Date:NativeDate,window:{},JEI_PRIVATE_APP:false,saved,
  $:id=>labels[id]??={textContent:''},seedMarketFromSystem(){},renderSystem(){},
  showFeedStatus(){},tradingWindow:()=>false};
 vm.createContext(sandbox);
 vm.runInContext('let system={};'+code+';saveCloseSnapshot=f=>saved.push(f.updated_at);'+bridge+
  ';globalThis.nativeTest={set:f=>system=f,current:()=>system};',sandbox);
 const close={data_date:'2026-12-04',updated_at:'2026-12-04 16:50',market:{mode:'今日收盤',stale:false},holdings:{}};
 sandbox.nativeTest.set(structuredClone(close));
 const before=sandbox.nativeTest.current();
 for(const incoming of [{...close,updated_at:'2026-12-04 16:08'},
   {...close,data_date:'2026-12-03',updated_at:'2026-12-03 23:55'},
   {...close,updated_at:'2026-12-04 18:05'},{...close,updated_at:'2026-12-04 99:99'},
   {...close,updated_at:'2026-12-04 17:59',risk:{reasons:'invalid non-array'}},
   ...['invalid non-array',{length:1},[null],[true],[[]]].map(priority=>({...close,updated_at:'2026-12-04 17:59',priority}))]){
  sandbox.window.JEI_NATIVE.onSystemData(JSON.stringify(incoming));
  assert.equal(sandbox.nativeTest.current(),before,'native callback must preserve newer displayed data and reject invalid/future clocks');
 }
 assert.deepEqual(saved,[],'rejected native data must not overwrite persisted close snapshots');
 const newer={...close,updated_at:'2026-12-04 17:59'};
 sandbox.window.JEI_NATIVE.onSystemData(JSON.stringify(newer));
 assert.equal(sandbox.nativeTest.current().updated_at,newer.updated_at);
 sandbox.nativeTest.set({...close,updated_at:'2026-12-04 19:00'});
 sandbox.window.JEI_NATIVE.onSystemData(JSON.stringify(close));
 assert.equal(sandbox.nativeTest.current().updated_at,close.updated_at,'a future-dated displayed clock must not block recovery');
 // Equal clocks may restore trust from a read-only persisted close.
 sandbox.nativeTest.set({...close,market:{...close.market,historical_readonly:true}});
 sandbox.window.JEI_NATIVE.onSystemData(JSON.stringify(close));
 assert.equal(sandbox.nativeTest.current().market.historical_readonly,undefined);
}
(async()=>{
 await ctx.api.refresh();
 assert.equal(calls.length,1);assert.match(calls[0],/^\/remote\/system.json\?ts=/);
 assert.equal(ctx.api.current().data_date,fixture.data_date);
 assert.equal(ctx.api.current().market.actionable,false,'fallback must never upgrade market trust');
 assert.deepEqual(Object.keys(ctx.api.current().holdings),[],'public feed strips holdings');
 assert.equal(timers.size,0);
 calls=[];
 ctx.fetch=async url=>{calls.push(url);if(url.startsWith('/'))throw Error('HTTP 503');return {ok:true,json:async()=>structuredClone(fixture)}};
 await ctx.api.refresh();assert.equal(calls.length,2);assert.match(calls[1],/^https:\/\/raw.githubusercontent.com\//);
 calls=[];
 ctx.fetch=async url=>{calls.push(url);return {ok:true,json:async()=>url.startsWith('/')?{updated_at:'today'}:structuredClone(fixture)}};
 await ctx.api.refresh();assert.equal(calls.length,2,'invalid primary schema falls back before changing displayed data');
 calls=[];
 ctx.fetch=async url=>{calls.push(url);return {ok:true,json:async()=>url.startsWith('/')?{...fixture,market:{}}:structuredClone(fixture)}};
 await ctx.api.refresh();assert.equal(calls.length,2,'empty market must trigger repository fallback');
 assert.equal(ctx.api.current().market.mode,fixture.market.mode);
 calls=[];
 ctx.fetch=async url=>{calls.push(url);return {ok:true,json:async()=>url.startsWith('/')?{...fixture,market:{...fixture.market,market_data_as_of:'2026-11-02'}}:structuredClone(fixture)}};
 await ctx.api.refresh();assert.equal(calls.length,2,'contradictory primary dates must select the repository fallback');
 // A stalled primary must start backup before its 12-second timeout.
 calls=[];let slowPrimary;
 ctx.fetch=url=>{calls.push(url);return url.startsWith('/')?new Promise(resolve=>{slowPrimary=resolve}):Promise.resolve({ok:true,json:async()=>structuredClone(fixture)})};
 const hedged=ctx.api.refresh();await flush();
 assert.equal(calls.length,1,'healthy fast primary avoids extra backup traffic');
 const hedge=[...timers.values()].find(t=>t.ms===1500);
 assert.ok(hedge,'backup must have a bounded head start delay');
 hedge.fn();await hedged;
 assert.equal(calls.length,2);assert.equal(timers.size,0,'winner clears all request timers');
 const winner=ctx.api.current();
 slowPrimary({ok:true,json:async()=>({...fixture,data_date:'2000-01-01'})});await flush();
 assert.equal(ctx.api.current(),winner,'losing source cannot overwrite the winner');
 const retained=ctx.api.current();calls=[];
 let lateResolve;
 ctx.fetch=url=>{calls.push(url);if(url.startsWith('/'))return new Promise(resolve=>{lateResolve=resolve});throw Error('offline')};
 const request=ctx.api.refresh();await flush();
 await ctx.api.refresh();assert.equal(calls.length,1,'concurrent refresh must not start another request');
 assert.equal(ctx.api.pending(),true);
 [...timers.values()].find(t=>t.ms===12000).fn();await request;
 assert.equal(ctx.api.pending(),false,'timeout must release future refreshes');
 assert.equal(ctx.api.current(),retained,'failed sources preserve last loaded feed');
 assert.match(elements.sysStatus.textContent,/更新失敗/);assert.equal(timers.size,0);
 lateResolve({ok:true,json:async()=>({...fixture,data_date:'2000-01-01'})});await flush();
 assert.equal(ctx.api.current(),retained,'late timed-out response must not overwrite the displayed feed');
 // A response whose body never finishes must also time out, then recover through backup.
 calls=[];ctx.fetch=async url=>{calls.push(url);return {ok:true,json:()=>url.startsWith('/')?new Promise(()=>{}):Promise.resolve(structuredClone(fixture))}};
 const bodyRequest=ctx.api.refresh();await flush();[...timers.values()].find(t=>t.ms===12000).fn();await bodyRequest;
 assert.equal(calls.length,2);assert.equal(ctx.api.pending(),false);assert.equal(timers.size,0);
 ctx.fetch=async()=>({ok:true,json:async()=>structuredClone(fixture)});
 await ctx.api.refresh();assert.match(elements.sysStatus.textContent,/已取得/);assert.ok(renderCount>=4);
 // Deployment limits can leave a fast HTTP200 primary frozen while GitHub is newer.
 class FeedDate extends Date {constructor(...a){super(...(a.length?a:['2026-12-04T11:00:00+08:00']))}static now(){return Date.parse('2026-12-04T11:00:00+08:00')}}
 ctx.Date=FeedDate;
 const oldLive={...fixture,data_date:'2026-12-04',updated_at:'2026-12-04 09:52',market:{mode:'盤中即時',live_valid:true}};
 const newer={...oldLive,updated_at:'2026-12-04 10:59'};
 calls=[];ctx.fetch=async url=>{calls.push(url);return {ok:true,json:async()=>structuredClone(url.startsWith('/')?oldLive:newer)}};
 await ctx.api.refresh();assert.equal(calls.length,2,'stale HTTP200 primary must probe repository');
 assert.equal(ctx.api.current().updated_at,newer.updated_at,'newer repository snapshot must win');
 for(const backup of [{...newer,updated_at:'2026-12-04 10:58'},{...newer,updated_at:'2026-12-04 09:51'},{...newer,updated_at:'2026-12-04 11:05'},null]){
  calls=[];ctx.fetch=async url=>{calls.push(url);if(!url.startsWith('/')&&backup===null)throw Error('offline');return {ok:true,json:async()=>structuredClone(url.startsWith('/')?oldLive:backup)}};
  await ctx.api.refresh();assert.equal(calls.length,2);assert.equal(ctx.api.current().updated_at,newer.updated_at,'older/future/offline sources must not regress the newer displayed snapshot');
  assert.match(elements.sysStatus.textContent,/備援尚無較新資料/);assert.equal(timers.size,0);assert.equal(ctx.api.pending(),false);
 }
 calls=[];ctx.fetch=async url=>{calls.push(url);return {ok:true,json:async()=>structuredClone(newer)}};
 await ctx.api.refresh();assert.equal(calls.length,1,'fresh fast primary must avoid redundant repository fetch');
 const staleStatus={...oldLive,market:{...oldLive.market,mode:'資料過期',stale:true,live_valid:false,historical_readonly:true}};
 const recovered={...newer,updated_at:'2026-12-04 11:00'};
 calls=[];ctx.fetch=async url=>{calls.push(url);return {ok:true,json:async()=>structuredClone(url.startsWith('/')?staleStatus:recovered)}};
 await ctx.api.refresh();assert.equal(calls.length,2,'explicit stale-status primary must probe repository for recovered data');
 assert.equal(ctx.api.current().updated_at,recovered.updated_at,'explicit stale-status primary must select newer recovered feed');
 class CloseDate extends Date {constructor(...a){super(...(a.length?a:['2026-12-04T19:00:00+08:00']))}static now(){return Date.parse('2026-12-04T19:00:00+08:00')}}
 ctx.Date=CloseDate;
 const latestClose={...fixture,data_date:'2026-12-04',updated_at:'2026-12-04 18:08',market:{mode:'今日收盤',close_count:1948,stale:false}};
 ctx.fetch=async()=>({ok:true,json:async()=>structuredClone(latestClose)});
 await ctx.api.refresh();
 const olderClose={...latestClose,updated_at:'2026-12-04 16:50'};
 for(const backup of [{...latestClose,updated_at:'2026-12-04 18:07'},null]){
  calls=[];ctx.fetch=async url=>{calls.push(url);if(!url.startsWith('/')&&backup===null)throw Error('offline');return {ok:true,json:async()=>structuredClone(url.startsWith('/')?olderClose:backup)}};
  await ctx.api.refresh();
  assert.equal(calls.length,2,'older official-close HTTP200 primary must probe backup');
  assert.equal(ctx.api.current().updated_at,latestClose.updated_at,'older close sources cannot regress displayed data');
 }
 const newerClose={...latestClose,updated_at:'2026-12-04 18:09'};
 ctx.fetch=async url=>({ok:true,json:async()=>structuredClone(url.startsWith('/')?olderClose:newerClose)});
 await ctx.api.refresh();assert.equal(ctx.api.current().updated_at,newerClose.updated_at);
 ctx.fetch=async url=>{if(url.startsWith('/'))throw Error('HTTP503');return {ok:true,json:async()=>structuredClone(latestClose)}};
 await ctx.api.refresh();assert.equal(ctx.api.current().updated_at,newerClose.updated_at,'older backup cannot regress display when primary fails');
 calls=[];ctx.fetch=async url=>{calls.push(url);return {ok:true,json:async()=>structuredClone(newerClose)}};
 await ctx.api.refresh();assert.equal(calls.length,1,'unchanged official close does not trigger extra backup traffic');
 const validClose={...latestClose,updated_at:'2026-12-04 18:10'};
 for(const bad of [{...latestClose,updated_at:'2026-12-04 19:05'},
   {...latestClose,updated_at:'2026-12-04 99:99'},
   {...latestClose,updated_at:'2026-12-03 18:10'},
   {...latestClose,data_date:'2026-02-30',updated_at:'2026-02-30 18:10'}]){
  calls=[];ctx.fetch=async url=>{calls.push(url);return {ok:true,json:async()=>structuredClone(url.startsWith('/')?bad:validClose)}};
  await ctx.api.refresh();
  assert.equal(calls.length,2,'invalid or future close clock must fall back before source selection');
  assert.equal(ctx.api.current().updated_at,validClose.updated_at);
  ctx.fetch=async url=>{if(url.startsWith('/'))throw Error('HTTP503');return {ok:true,json:async()=>structuredClone(bad)}};
  await ctx.api.refresh();assert.equal(ctx.api.current().updated_at,validClose.updated_at,'invalid backup must preserve the last valid feed');
  assert.equal(ctx.api.pending(),false);assert.equal(timers.size,0);
 }
 calls=[];ctx.fetch=async url=>{calls.push(url);return {ok:true,json:async()=>({...validClose,updated_at:'2026-12-04 19:02'})}};
 await ctx.api.refresh();assert.equal(calls.length,1,'existing two-minute clock-skew tolerance remains allowed');
 // Cold starts have no newer displayed clock to expose a frozen deployment.
 class LateDate extends Date {constructor(...a){super(...(a.length?a:['2026-12-04T23:00:00+08:00']))}static now(){return Date.parse('2026-12-04T23:00:00+08:00')}}
 ctx.Date=LateDate;
 for(const mode of ['今日收盤','最近收盤']){
  const primary={...latestClose,updated_at:'2026-12-04 19:09',market:{...latestClose.market,mode}};
  const backup={...primary,updated_at:'2026-12-04 21:38'};
  ctx.api.set({});calls=[];
  ctx.fetch=async url=>{calls.push(url);return {ok:true,json:async()=>structuredClone(url.startsWith('/')?primary:backup)}};
  await ctx.api.refresh();
  assert.equal(calls.length,2,'cold start must compare an hour-old close publication with backup');
  assert.equal(ctx.api.current().updated_at,backup.updated_at);
  assert.equal(ctx.api.current().market.stale,false,'source probe must not relabel verified close as stale');
  for(const older of [{...primary,updated_at:'2026-12-04 19:08'},null]){
   ctx.api.set({});calls=[];
   ctx.fetch=async url=>{calls.push(url);if(!url.startsWith('/')&&older===null)throw Error('offline');return {ok:true,json:async()=>structuredClone(url.startsWith('/')?primary:older)}};
   await ctx.api.refresh();
   assert.equal(ctx.api.current().updated_at,primary.updated_at,'older/offline backup must retain the valid close');
   assert.equal(ctx.api.current().market.stale,false);
   assert.equal(ctx.api.pending(),false);assert.equal(timers.size,0);
  }
 }
 for(const updated_at of ['2026-12-04 22:00','2026-12-04 22:59']){
  ctx.api.set({});calls=[];
  ctx.fetch=async url=>{calls.push(url);return {ok:true,json:async()=>({...latestClose,updated_at})}};
  await ctx.api.refresh();assert.equal(calls.length,1,'close publication at most one hour old avoids redundant backup traffic');
 }
 console.log('PASS system feed source clocks, primary, backup, schema, timeout, body stall, overlap, late response, retry, official-close monotonicity and privacy recovery');
})().catch(e=>{console.error(e);process.exitCode=1});

// Close snapshots survive restarts, but never become today's trusted feed.
for(const source of [html,offline]){
 const cacheCode=source.slice(source.indexOf('const CLOSE_CACHE_KEY='),source.indexOf('async function fetchSystemSource'));
 const recentCode=source.slice(source.indexOf('function isRecentCloseObservation('),source.indexOf('function updateFeedFreshness('));
 const entries=new Map(), labels={};
 class FixedDate extends Date { constructor(...args){super(...(args.length?args:['2026-11-04T05:00:00+08:00']))} }
 const sandbox={Date:FixedDate,localStorage:{getItem:k=>entries.get(k)||null,setItem:(k,v)=>entries.set(k,v)},
  $:id=>labels[id]??={textContent:''},seedMarketFromSystem(){},renderSystem(){},showFeedStatus(){}};
 vm.createContext(sandbox);
 vm.runInContext('let system={};'+recentCode+cacheCode+';globalThis.testCache={save:saveCloseSnapshot,restore:restoreCloseSnapshot,current:()=>system,key:CLOSE_CACHE_KEY}',sandbox);
 const close={data_date:'2026-11-03',updated_at:'2026-11-03 23:55',market:{mode:'今日收盤',close_count:1967,stale:false,live_valid:true},risk:{as_of:'2026-11-03',score:40},holdings:{private:'secret'},api_key:'secret'};
 sandbox.testCache.save(close);
 const saved=JSON.parse(entries.get(sandbox.testCache.key));
 assert.equal(Object.hasOwn(saved,'holdings'),false);assert.equal(Object.hasOwn(saved,'api_key'),false);
 assert.equal(sandbox.testCache.restore(),true);
 assert.equal(sandbox.testCache.current().market.stale,true);
 assert.equal(sandbox.testCache.current().market.live_valid,false);
 assert.equal(sandbox.testCache.current().market.actionable,false);
 assert.equal(sandbox.testCache.current().updated_at,close.updated_at,'cache never rewrites original quote time');
 const validCache=entries.get(sandbox.testCache.key),visible=sandbox.testCache.current();
 const wrongRisk={...close,risk:{...close.risk,as_of:'2026-11-02'}};
 sandbox.testCache.save(wrongRisk);
 assert.equal(entries.get(sandbox.testCache.key),validCache,'wrong-day risk must not overwrite verified close cache');
 entries.set(sandbox.testCache.key,JSON.stringify(wrongRisk));
 assert.equal(sandbox.testCache.restore(),false,'wrong-day risk cache must not restore');
 assert.equal(sandbox.testCache.current(),visible,'rejected risk cache preserves displayed feed');
 entries.set(sandbox.testCache.key,validCache);
 for(const updated_at of ['2026-11-04 05:03','2030-01-01 16:00','2026-11-03 24:00','2026-11-03 23:55:00']){
  const future={...close,updated_at};
  sandbox.testCache.save(future);
  assert.equal(entries.get(sandbox.testCache.key),validCache,'future or noncanonical check clock must not overwrite verified cache');
  entries.set(sandbox.testCache.key,JSON.stringify(future));
  assert.equal(sandbox.testCache.restore(),false,'future or noncanonical check clock must not restore');
  assert.equal(sandbox.testCache.current(),visible,'rejected future cache preserves displayed feed');
  entries.set(sandbox.testCache.key,validCache);
 }
 for(const close_count of [undefined,'unknown','500',{},[500],500.5]){
  const invalidCount={...close,market:{...close.market,close_count}};
  sandbox.testCache.save(invalidCount);
  assert.equal(entries.get(sandbox.testCache.key),validCache,'invalid close count must not overwrite verified cache');
  entries.set(sandbox.testCache.key,JSON.stringify(invalidCount));
  assert.equal(sandbox.testCache.restore(),false,'invalid close count must not restore');
  assert.equal(sandbox.testCache.current(),visible,'invalid close count preserves displayed feed');
  entries.set(sandbox.testCache.key,validCache);
 }

 sandbox.testCache.save({...close,data_date:'2026-11-02',updated_at:'2026-11-02 16:00'});
 assert.equal(JSON.parse(entries.get(sandbox.testCache.key)).data_date,'2026-11-03','older close cannot replace newer snapshot');
 entries.set(sandbox.testCache.key,'{broken');assert.equal(sandbox.testCache.restore(),false);
 entries.set(sandbox.testCache.key,JSON.stringify({...close,data_date:'2026-10-01',updated_at:'2026-10-01 16:00'}));
 assert.equal(sandbox.testCache.restore(),false,'expired snapshots rejected');
 entries.clear();sandbox.testCache.save({...close,market:{...close.market,mode:'盤中即時'}});
 assert.equal(entries.size,0,'intraday feed must not overwrite official-close cache');
 sandbox.localStorage.getItem=()=>{throw Error('storage disabled')};
 assert.equal(sandbox.testCache.restore(),false);assert.doesNotThrow(()=>sandbox.testCache.save(close));
 let nativeStored='';
 sandbox.JEINative={loadCloseSnapshot:()=>nativeStored,saveCloseSnapshot:raw=>{nativeStored=raw}};
 sandbox.testCache.save(close);
 assert.equal(JSON.parse(nativeStored).data_date,'2026-11-03','native cache works even when localStorage is disabled');
 assert.equal(sandbox.testCache.restore(),true,'packaged and remote UI share native persistence');
 assert.equal(Object.hasOwn(JSON.parse(nativeStored),'holdings'),false);
 const validNative=nativeStored,nativeVisible=sandbox.testCache.current();
 sandbox.testCache.save(wrongRisk);
 assert.equal(nativeStored,validNative,'wrong-day risk must not overwrite native close cache');
 nativeStored=JSON.stringify(wrongRisk);
 assert.equal(sandbox.testCache.restore(),false,'wrong-day native risk cache must not restore');
 assert.equal(sandbox.testCache.current(),nativeVisible,'rejected native cache preserves displayed feed');
 nativeStored=validNative;
 for(const updated_at of ['2026-11-04 05:03','2030-01-01 16:00','2026-11-03 24:00','2026-11-03 23:55:00']){
  const future={...close,updated_at};
  sandbox.testCache.save(future);
  assert.equal(nativeStored,validNative,'future or noncanonical check clock must not overwrite native cache');
  nativeStored=JSON.stringify(future);
  assert.equal(sandbox.testCache.restore(),false,'future or noncanonical native check clock must not restore');
  assert.equal(sandbox.testCache.current(),nativeVisible,'rejected future native cache preserves displayed feed');
  nativeStored=validNative;
 }
 for(const close_count of [undefined,'unknown','500',{},[500],500.5]){
  const invalidCount={...close,market:{...close.market,close_count}};
  sandbox.testCache.save(invalidCount);
  assert.equal(nativeStored,validNative,'invalid close count must not overwrite native cache');
  nativeStored=JSON.stringify(invalidCount);
  assert.equal(sandbox.testCache.restore(),false,'invalid native close count must not restore');
  assert.equal(sandbox.testCache.current(),nativeVisible,'invalid native count preserves displayed feed');
  nativeStored=validNative;
 }


}
console.log('PASS browser and packaged close snapshots: persistence, read-only replay, privacy whitelist, rollback, invalid/expired/live rejection and blocked storage');
