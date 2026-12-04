'use strict';
// Execute the shipped page's refresh function with controlled public-report I/O.
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const page=fs.readFileSync('remote/pick_validation.html','utf8');
const source=page.match(/(?:let refreshGeneration[^\n]*\n)?async function refresh\(\)\{[\s\S]*?(?=\n\$\('group'\))/)?.[0];
assert.ok(source,'shipped refresh function required');
const valid=day=>({schema:1,mode:'forward_official_close_pick_validation',picks:[],updated_at:day});
const response=data=>({ok:true,json:async()=>data});
const deferred=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b});return {promise,resolve,reject}};
function fixture(fetch){
 const status={textContent:''},timers=new Set(),budgets=[];
 const ctx={fetch,AbortController,Date,$:()=>status,render:()=>{},
  setTimeout:(fn,ms)=>{budgets.push(ms);const id=setTimeout(()=>{timers.delete(id);fn()},Math.min(ms,15));timers.add(id);return id},
  clearTimeout:id=>{clearTimeout(id);timers.delete(id)}};
 vm.createContext(ctx);vm.runInContext('let report=null;\n'+source+'\nglobalThis.run=refresh;globalThis.current=()=>report;',ctx);
 return {ctx,status,budgets,timers,close:()=>{for(const id of timers)clearTimeout(id)}};
}
async function bounded(promise){let id;try{await Promise.race([promise,new Promise((_,reject)=>{id=setTimeout(()=>reject(Error('refresh never settled')),80)})])}finally{clearTimeout(id)}}
const tests=[
 ['stalled headers settle visibly and a subsequent retry succeeds',async()=>{
  let n=0,signal;const f=fixture((url,options)=>{signal=options.signal;return ++n===1?new Promise(()=>{}):Promise.resolve(response(valid('new')))});
  try{await bounded(f.ctx.run());assert.match(f.status.textContent,/逾時/);assert.equal(signal.aborted,true);assert.equal(f.ctx.current(),null);assert.deepEqual(f.budgets,[12000]);await bounded(f.ctx.run());assert.equal(f.ctx.current().updated_at,'new');assert.equal(f.timers.size,0)}finally{f.close()}
 }],
 ['stalled response body shares the whole-request deadline',async()=>{
  const f=fixture(async()=>({ok:true,json:()=>new Promise(()=>{})}));try{await bounded(f.ctx.run());assert.match(f.status.textContent,/逾時/);assert.equal(f.ctx.current(),null);assert.equal(f.timers.size,0)}finally{f.close()}
 }],
 ['late old success cannot overwrite a newer completed refresh',async()=>{
  const old=deferred();let n=0;const f=fixture(()=>++n===1?old.promise:Promise.resolve(response(valid('new'))));
  try{const pending=f.ctx.run();await f.ctx.run();old.resolve(response(valid('old')));await pending;assert.equal(f.ctx.current().updated_at,'new');assert.equal(f.timers.size,0)}finally{f.close()}
 }],
 ['late old error cannot replace the current successful status',async()=>{
  const old=deferred();let n=0;const f=fixture(()=>++n===1?old.promise:Promise.resolve(response(valid('new'))));
  try{const pending=f.ctx.run();await f.ctx.run();f.status.textContent='CURRENT';old.reject(Error('old failed'));await pending;assert.equal(f.status.textContent,'CURRENT');assert.equal(f.ctx.current().updated_at,'new')}finally{f.close()}
 }],
 ['HTTP and schema errors retain the dated previous report explicitly',async()=>{
  for(const broken of [{ok:false,status:503},response({schema:0,picks:[]})]){
   let n=0;const f=fixture(async()=>++n===1?response(valid('2026-12-03 15:01')):broken);
   try{await f.ctx.run();await f.ctx.run();assert.equal(f.ctx.current().updated_at,'2026-12-03 15:01');assert.match(f.status.textContent,/保留上次報告/);assert.match(f.status.textContent,/2026-12-03 15:01/);assert.equal(f.timers.size,0)}finally{f.close()}
  }
 }],
];
(async()=>{let passed=0;for(const [name,test] of tests){try{await test();passed++;console.log('PASS '+name)}catch(e){console.error('FAIL '+name+': '+e.message)}}console.log(`Pick report fetch: ${passed}/${tests.length}`);if(passed!==tests.length)process.exitCode=1})();
