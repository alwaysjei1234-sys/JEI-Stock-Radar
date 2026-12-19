const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const html=fs.readFileSync('remote/index.html','utf8');
const scripts=[...html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)];
let checked=0;
for(const [,attrs,body] of scripts){
 if(/\bsrc\s*=/.test(attrs)||!body.trim())continue;
 new vm.Script(body,{filename:'remote/index.html inline script '+(++checked)});
}
assert.ok(checked>0,'dashboard inline scripts were not found');
for(const id of ['jeiPickSync','jeiPickOverview','jeiPickRows','jeiPickDetails','jeiPickDetailsSummary']){
 assert.ok(html.includes('id="'+id+'"')||html.includes("id='"+id+"'"),'missing dashboard control '+id);
}
for(const id of ['jeiTargetPrice','jeiTargetReports','jeiTargetRun','jeiTargetResult']){
 assert.ok(!html.includes('id="'+id+'"')&&!html.includes("id='"+id+"'"),'manual-only broker research form must stay removed: '+id);
}
assert.ok(html.includes('Automatic verified-data panels will replace them after source integration'),'unavailable broker data must not be fabricated');
assert.ok(html.includes('window.JEI_refreshPickPerformance=syncPicks'),'missing performance refresh entrypoint');
assert.ok(html.includes('if(Number(v.completed)<=0)continue;'),'unmatured windows must not appear as zero-performance rows');
assert.ok(html.includes('未到期不列為 0%'),'unmatured windows must be clearly labeled');
assert.ok(html.includes('<details id="jeiPickDetails"'),'performance breakdown should be collapsed by default');
console.log('JEI dashboard inline JavaScript syntax and key controls verified:',checked);

// Execute actual renderSystem + freshness gate; no browser or live I/O.
for(const file of ['remote/index.html','app/src/main/assets/index.html']){
 const source=fs.readFileSync(file,'utf8');
 const render=source.slice(source.indexOf('function renderSystem(){'),source.indexOf('\nfunction freshPartialQuotes('));
 const gate=source.slice(source.indexOf('function isTrustedFeed('),source.indexOf('function isRecentCloseObservation('));
 assert.ok(render.startsWith('function renderSystem(){')&&render.trimEnd().endsWith('}'));
 for(const [clock,stopped,verified] of [
  ['2026-12-11T13:05:00+08:00',false,true],
  ['2026-12-11T13:20:00+08:00',false,false],
  ['2026-12-11T18:00:00+08:00',false,false],
  ['2026-12-11T13:05:00+08:00',true,false]]){
  const nodes={};
  class FixedDate extends Date{constructor(...a){super(...(a.length?a:[clock]));}static now(){return Date.parse(clock);}}
  const ctx={Date:FixedDate,Intl,system:{data_date:'2026-12-11',updated_at:'2026-12-11 13:03',
   risk:{as_of:'2026-12-11',actionable:!stopped},market:{mode:'盤中即時',stale:false,
    live_valid:true,live_count:1151,close_count:1958,live_coverage_pct:58.8}},
   $:id=>nodes[id]??={textContent:'',className:''},riskEmoji:()=>'',isRecentCloseObservation:()=>false};
  for(const name of render.matchAll(/\b((?:render|update)\w+)\(/g))if(name[1]!=='renderSystem')ctx[name[1]]=()=>{};
  vm.createContext(ctx);vm.runInContext(gate+'\n'+render+'\nrenderSystem();',ctx);
  assert.equal(nodes.liveDiagnostics.textContent.includes('✓ 已驗證'),verified,
   file+' current diagnostics trust must agree with actual time/risk gate at '+clock);
  assert.equal(nodes.riskTime.textContent.includes('盤中即時 1151檔'),verified,
   file+' stale source flag cannot label the current feed as live');
 }
}
console.log('PASS: both dashboard assets render current live trust, expiry, closed session and suspension consistently');

// Explicit malformed permissions must not render an intraday snapshot as verified.
for(const file of ['remote/index.html','app/src/main/assets/index.html']){
 const source=fs.readFileSync(file,'utf8');
 const render=source.slice(source.indexOf('function renderSystem(){'),source.indexOf('\nfunction freshPartialQuotes('));
 const gate=source.slice(source.indexOf('function isTrustedFeed('),source.indexOf('function isRecentCloseObservation('));
 for(const [group,key,allowed] of [['market','historical_readonly',false],['market','no_new_picks',false],['market','actionable',true],['risk','actionable',true]]){
  for(const value of [null,0,1,'false','true',[],{},allowed]){
   const clock='2026-12-11T13:05:00+08:00',nodes={};
   class FixedDate extends Date{constructor(...a){super(...(a.length?a:[clock]));}static now(){return Date.parse(clock);}}
   const feed={data_date:'2026-12-11',updated_at:'2026-12-11 13:03',
    risk:{as_of:'2026-12-11',actionable:true},market:{mode:'盤中即時',stale:false,live_valid:true,live_count:1151,close_count:1958}};
   feed[group][key]=value;
   const original=JSON.stringify(feed),valid=typeof value==='boolean';
   const ctx={Date:FixedDate,Intl,system:feed,$:id=>nodes[id]??={textContent:'',className:''},riskEmoji:()=>'',isRecentCloseObservation:()=>false};
   for(const name of render.matchAll(/\b((?:render|update)\w+)\(/g))if(name[1]!=='renderSystem')ctx[name[1]]=()=>{};
   vm.createContext(ctx);vm.runInContext(gate+'\n'+render+'\nrenderSystem();',ctx);
   const label=file+' '+group+'.'+key+'='+JSON.stringify(value);
   assert.equal(vm.runInContext('isTrustedFeed()',ctx),valid,label);
   assert.equal(nodes.liveDiagnostics.textContent.includes('✓ 已驗證'),valid,label);
   assert.equal(nodes.riskTime.textContent.includes('盤中即時 1151檔'),valid,label);
   assert.equal(JSON.stringify(feed),original,'render must preserve source '+label);
  }
 }
}
console.log('PASS: malformed explicit safety flags cannot authorize verified browser/Android displays');

 // Closed-session metadata must reach the packaged renderer as well as web.
 for(const file of ['remote/index.html','app/src/main/assets/index.html']){
  const source=fs.readFileSync(file,'utf8'),nodes={};
  const render=source.slice(source.indexOf('function renderSystem(){'),source.indexOf('\nfunction freshPartialQuotes('));
  const trust=source.slice(source.indexOf('function isTrustedFeed('),source.indexOf('function syncScreenSectors('));
  const feed={data_date:'2026-12-18',updated_at:'2026-12-18 21:03',
   risk:{as_of:'2026-12-18',actionable:false,reasons:[]},
   market:{mode:'最近收盤',stale:true,historical_readonly:true,live_valid:false,
    close_count:1969,live_count:0,no_new_picks:true,session_status:'休市',
    session_reason:'週末例假日',next_expected_session:'2026-12-21',status_updated_at:'2026-12-19 00:11'}};
  class FixedDate extends Date{constructor(...a){super(...(a.length?a:['2026-12-19T16:00:00+08:00']));}static now(){return Date.parse('2026-12-19T16:00:00+08:00');}}
  const ctx={Date:FixedDate,Intl,system:structuredClone(feed),$:id=>nodes[id]??={textContent:'',className:'',style:{}},riskEmoji:()=>''};
  for(const name of render.matchAll(/\b((?:render|update)\w+)\(/g))if(!['renderSystem','updateFeedFreshness'].includes(name[1]))ctx[name[1]]=()=>{};
  vm.createContext(ctx);vm.runInContext(trust+'\n'+render+'\nrenderSystem();',ctx);
  assert.equal(vm.runInContext('isTrustedFeed()',ctx),false,file);
  assert.match(nodes.riskTime.textContent,/今日休市：週末例假日.*最近有效收盤 2026-12-18.*狀態更新 2026-12-19 00:11/,file);
  assert.equal(nodes.marketState.textContent,'休市・最近收盤 2026-12-18',file);
  assert.match(nodes.liveDiagnostics.textContent,/今日休市.*下次預定交易日 2026-12-21.*本日不產生新選股/,file);
  assert.doesNotMatch(nodes.liveDiagnostics.textContent,/盤中行情診斷|✓ 已驗證/,file);
  assert.match(nodes.feedFreshness.textContent,/前次收盤觀察（非即時）.*非今日資料/,file);
  assert.equal(JSON.stringify(ctx.system),JSON.stringify(feed),file+' must preserve source');
 }
 console.log('PASS: browser and packaged Android show closure reason, last close and next session consistently');
