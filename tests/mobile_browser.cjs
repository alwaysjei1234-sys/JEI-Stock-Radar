const assert=require('node:assert/strict');
const http=require('node:http');
const fs=require('node:fs/promises');
const path=require('node:path');
const {chromium}=require('playwright');

const ROOT=path.resolve(__dirname,'..');
const MIME={'.html':'text/html; charset=utf-8','.json':'application/json; charset=utf-8','.js':'application/javascript; charset=utf-8'};
const server=http.createServer(async(req,res)=>{
  const url=new URL(req.url,'http://localhost');
  let decoded;
  try{decoded=decodeURIComponent(url.pathname)}catch{res.writeHead(400).end();return}
  const target=path.resolve(ROOT,'.'+decoded);
  if(!target.startsWith(ROOT+path.sep)){res.writeHead(403).end();return}
  try{
    const fixtureRoutes={
      '/remote/free_research.json':'free_research.json',
      '/remote/working_capital.json':'working_capital.json',
      '/remote/daily_news_watch.json':'daily_news_watch.json',
      '/remote/video_upload_watch.json':'video_upload_watch.json'
    };
    const source=fixtureRoutes[decoded] ? path.join(ROOT,'tests','fixtures',fixtureRoutes[decoded]) : target;
    const bytes=await fs.readFile(source);
    res.writeHead(200,{'Content-Type':MIME[path.extname(target)]||'text/plain','Cache-Control':'no-store'});
    res.end(bytes);
  }catch{res.writeHead(404).end()}
});
function listen(){return new Promise(resolve=>server.listen(0,'127.0.0.1',()=>resolve(server.address().port)))}
function close(){return new Promise(resolve=>server.close(resolve))}
async function verifyOfflineRecovery(browser,base){
 const ctx=await browser.newContext({viewport:{width:390,height:844},isMobile:true});
 const p=await ctx.newPage(),errors=[];
 p.on('pageerror',e=>errors.push(e.message));
 await p.clock.setFixedTime(new Date('2026-11-04T05:00:00+08:00'));
 const feed=JSON.parse(await fs.readFile(path.join(ROOT,'remote/system.json'),'utf8'));
 Object.assign(feed,{data_date:'2026-11-03',updated_at:'2026-11-03 23:55'});
 feed.risk={...feed.risk,as_of:feed.data_date};
 Object.assign(feed.market,{market_data_as_of:feed.data_date,mode:'最近收盤',close_count:1967,stale:true,historical_readonly:true});
 feed.holdings={secret:{cost:123,shares:999}};
 feed.private_token='must never persist';
 let offline=false;
 await p.route('**/*.json**',route=>{
  if(offline)return route.abort();
  if(route.request().url().includes('/system.json'))return route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(feed)});
  return route.continue();
 });
 await p.goto(base+'index.html',{waitUntil:'domcontentloaded'});
 await p.waitForFunction(()=>!!localStorage.getItem(CLOSE_CACHE_KEY)&&!systemFetchPending);
 const stored=await p.evaluate(()=>JSON.parse(localStorage.getItem(CLOSE_CACHE_KEY)));
 assert.equal(stored.data_date,'2026-11-03');
 assert.equal(Object.hasOwn(stored,'holdings'),false,'private holdings must never enter the public close cache');
 assert.equal(Object.hasOwn(stored,'private_token'),false,'unknown root fields must never enter cache');
 offline=true;
 await p.reload({waitUntil:'domcontentloaded'});
 await p.waitForFunction(()=>/更新失敗/.test(document.querySelector('#sysStatus').textContent));
 assert.match(await p.locator('#sysStatus').innerText(),/保留 2026-11-03 收盤歷史參考/);
 assert.match(await p.locator('#feedFreshness').innerText(),/前次收盤/);
 assert.match(await p.locator('#riskTitle').innerText(),/前次收盤/);
 assert.equal(await p.evaluate(()=>isTrustedFeed()),false,'cached close must never authorize current trading');
 assert.equal(await p.evaluate(()=>system.market.live_valid),false);
 assert.equal(await p.evaluate(()=>isRecentCloseObservation()),true);
 // Native callback shares the same cache path, including the bundled fallback UI.
 await p.goto(base.replace('/remote/','/app/src/main/assets/')+'index.html',{waitUntil:'domcontentloaded'});
 await p.evaluate(raw=>window.JEI_NATIVE.onSystemData(raw),JSON.stringify(feed));
 const cachedBefore=await p.evaluate(()=>localStorage.getItem(CLOSE_CACHE_KEY));
 for(const incoming of [{...feed,updated_at:'2026-11-03 23:54'},
   {...feed,data_date:'2026-11-04',updated_at:'2026-11-04 05:05',market:{...feed.market,market_data_as_of:'2026-11-04'}}]){
  await p.evaluate(raw=>window.JEI_NATIVE.onSystemData(raw),JSON.stringify(incoming));
  assert.equal(await p.evaluate(()=>system.updated_at),feed.updated_at,'native callback cannot regress or future-date the displayed feed');
  assert.equal(await p.evaluate(()=>localStorage.getItem(CLOSE_CACHE_KEY)),cachedBefore,'rejected native callback preserves the close cache');
 }
 console.log('PASS native callback rejects older/future feeds and preserves close cache');
 await p.reload({waitUntil:'domcontentloaded'});
 await p.waitForFunction(()=>/更新失敗/.test(document.querySelector('#sysStatus').textContent));
 assert.match(await p.locator('#riskTitle').innerText(),/前次收盤/);
 // Broken and expired caches fail closed without breaking startup.
 await p.evaluate(()=>localStorage.setItem(CLOSE_CACHE_KEY,'{broken'));
 await p.reload({waitUntil:'domcontentloaded'});
 assert.equal(await p.evaluate(()=>isRecentCloseObservation()),false);
 await p.evaluate(raw=>localStorage.setItem(CLOSE_CACHE_KEY,raw),JSON.stringify({...stored,data_date:'2026-10-01',updated_at:'2026-10-01 16:00',market:{...stored.market,market_data_as_of:'2026-10-01'}}));
 await p.reload({waitUntil:'domcontentloaded'});
 assert.equal(await p.evaluate(()=>isRecentCloseObservation()),false,'expired cache must not restore');
 assert.deepEqual(errors,[]);
 await ctx.close();
 console.log('PASS offline restart restores dated close in browser and bundled UI; private data excluded; malformed and expired snapshots rejected');
}
async function verifyOfficialCloseRecovery(browser,base){
 const context=await browser.newContext({viewport:{width:390,height:844},isMobile:true});
 try{
  const p=await context.newPage();
  const source=JSON.parse(await fs.readFile(path.join(ROOT,'remote/system.json'),'utf8'));
  // This fixture is a verified close, independent of the committed intraday snapshot clock.
  const stamp=new Date(source.data_date+'T16:00:00+08:00');
  const at=minutes=>new Date(stamp.getTime()+(minutes+480)*60000).toISOString().slice(0,16).replace('T',' ');
  const close={...source,updated_at:at(0),market:{...source.market,mode:'今日收盤',stale:false}};
  let primary={...close,updated_at:at(-120)},backup=close,requests=0,failed=false;
  await p.clock.setFixedTime(new Date(stamp.getTime()+60*60000));
  await p.route('https://**',route=>route.abort());
  await p.route('https://raw.githubusercontent.com/alwaysjei1234-sys/JEI-Stock-Radar/main/remote/system.json**',route=>{
   requests++;return route.fulfill({contentType:'application/json',body:JSON.stringify(backup)});
  });
  await p.route(base+'system.json**',route=>failed?route.fulfill({status:503,body:'offline'}):route.fulfill({contentType:'application/json',body:JSON.stringify(primary)}));
  await p.goto(base+'index.html',{waitUntil:'domcontentloaded'});
  await p.waitForFunction(()=>/已取得/.test(document.querySelector('#sysStatus').textContent));
  assert.equal(await p.evaluate(()=>system.updated_at),close.updated_at,'cold start must select newer backup over an hour-old official-close primary');
  assert.equal(requests,1,'cold-start close probe performs one repository read');
  assert.equal(await p.evaluate(()=>isRecentCloseObservation()),true,'official-close fixture must satisfy actual post-close timestamp gate');
  const saved=await p.evaluate(()=>localStorage.getItem(CLOSE_CACHE_KEY)),before=requests;
  primary={...close,updated_at:at(-20)};backup={...close,updated_at:at(-1)};
  await p.evaluate(()=>refreshSystem());
  assert.equal(requests,before+1,'older official close primary must probe backup');
  assert.equal(await p.evaluate(()=>system.updated_at),close.updated_at);
  assert.equal(await p.evaluate(()=>localStorage.getItem(CLOSE_CACHE_KEY)),saved,'older close sources must preserve cache');
  backup={...close,updated_at:at(1)};
  await p.evaluate(()=>refreshSystem());
  assert.equal(await p.evaluate(()=>system.updated_at),backup.updated_at,'newer official close backup must recover');
  const recovered=backup.updated_at;failed=true;backup=close;
  await p.evaluate(()=>refreshSystem());
  assert.equal(await p.evaluate(()=>system.updated_at),recovered,'failed primary plus older backup cannot regress display');
  assert.equal(await p.evaluate(()=>JSON.parse(localStorage.getItem(CLOSE_CACHE_KEY)).updated_at),recovered);
  failed=false;backup={...close,updated_at:at(2)};
  for(const invalid of [at(65),'invalid-clock']){
   primary={...close,updated_at:invalid};const beforeInvalid=requests;
   await p.evaluate(()=>refreshSystem());
   assert.equal(requests,beforeInvalid+1,'invalid/future official close must select valid backup');
   assert.equal(await p.evaluate(()=>system.updated_at),backup.updated_at);
  }
  const validStamp=backup.updated_at;failed=true;backup={...close,updated_at:at(65)};
  await p.evaluate(()=>refreshSystem());
  assert.equal(await p.evaluate(()=>system.updated_at),validStamp,'future backup cannot replace last valid feed');
  assert.equal(await p.evaluate(()=>JSON.parse(localStorage.getItem(CLOSE_CACHE_KEY)).updated_at),validStamp);
  console.log('PASS official close source clocks, primary/backup monotonicity, newer recovery and persisted cache');
 }finally{await context.close()}
}
async function run(){
  const port=await listen(),base='http://127.0.0.1:'+port+'/remote/';
  const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
  try{
  await verifyOfflineRecovery(browser,base);
  await verifyOfficialCloseRecovery(browser,base);
  const context=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
  const page=await context.newPage(),errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.route('https://jei-stock-radar.vercel.app/api/consult**',route=>route.request().method()==='POST'?
    route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({ok:true,verified:true,free_only:true})}):
    route.fulfill({
    status:200,contentType:'application/json',
    body:JSON.stringify({ok:true,free_only:true,paid_gateway:false,providers:{
      groq_oss:{label:'GPT-OSS 120B',server_key:true,model:'test-free'},
      gemini_free:{server_key:false},groq_qwen:{server_key:true},openrouter_free:{server_key:false}
    }})
  }));

  // Serve the checked-in feed deterministically; external GitHub availability is not a UI test.
  const onlineFeed=JSON.parse(await fs.readFile(path.join(ROOT,'remote','system.json'),'utf8'));
  const feedClock=new Date(onlineFeed.updated_at.replace(' ','T')+':00+08:00');
  await page.clock.setFixedTime(feedClock);
  let backupRequests=0,backupFeed=null;
  await page.route('https://raw.githubusercontent.com/alwaysjei1234-sys/JEI-Stock-Radar/main/remote/system.json**',async route=>{
    backupRequests++;
    const body=backupFeed?JSON.stringify(backupFeed):JSON.stringify(onlineFeed);
    await route.fulfill({status:200,contentType:'application/json',body});
  });
  await page.goto(base+'index.html',{waitUntil:'domcontentloaded'});
  await page.locator('#riskBox').waitFor({state:'visible'});
  await page.locator('#homeQuick').waitFor({state:'visible'});
  await page.locator('#feedGate').waitFor({state:'visible'});
  assert.match(await page.locator('#feedGate').innerText(),/行情|收盤|盤中/);
  assert.match(await page.locator('#quickRisk').innerText(),/大盤|前次收盤|風險/);
  assert.equal(await page.locator('#quickHold').isVisible(),false,'personal holdings summary is absent from visitor edition');
  assert.equal(await page.locator('#totalPnl').isVisible(),false,'visitor never sees owner profit/loss metric');
  assert.equal(await page.locator('#portfolioRisk').isVisible(),false,'visitor never sees owner risk metric');
  assert.match(await page.locator('#quickAttack').innerText(),/主攻/);
  assert.equal(await page.locator('#holdTriage').isVisible(),false,'private triage never shown on public browser');
  assert.equal(await page.locator('#holdToolbar').isVisible(),false,'private sort/filter controls never shown on public browser');
  assert.equal(await page.locator('#privateRotate').isVisible(),false,'private rotation comparison never shown on public browser');
  await page.waitForFunction(()=>/已取得|已連線/.test(document.querySelector('#sysStatus')?.textContent||''),null,{timeout:15000});
  const backupBeforeFailure=backupRequests;
  await page.route(base+'system.json**',route=>route.fulfill({status:503,body:'temporary unavailable'}));
  await page.evaluate(async()=>{await refreshSystem()});
  assert.equal(backupRequests,backupBeforeFailure+1,'browser loads repository backup when primary is unavailable');
  assert.match(await page.locator('#sysStatus').innerText(),/已取得/);
  await page.unroute(base+'system.json**');
  await page.evaluate(async()=>{await refreshSystem()});
  assert.equal(backupRequests,backupBeforeFailure+1,'recovered primary is used on the next refresh');
  console.log('PASS browser system feed switches to backup and recovers primary');
  // Exercise the intraday source-selection branch independently of whether
  // today's checked-in production snapshot is now an official close.
  const probeFeed={...onlineFeed,market:{...onlineFeed.market,mode:'盤中即時'}};
  await page.route(base+'system.json**',route=>route.fulfill({contentType:'application/json',body:JSON.stringify(probeFeed)}));
  await page.clock.setFixedTime(new Date(feedClock.getTime()+20*60000));
  backupFeed={...onlineFeed,updated_at:new Date(feedClock.getTime()+19*60000+8*3600000).toISOString().slice(0,16).replace('T',' ')};
  const beforeStale=backupRequests;
  await page.evaluate(async()=>{await refreshSystem()});
  assert.equal(backupRequests,beforeStale+1,'stale HTTP200 primary probes repository immediately');
  assert.equal(await page.evaluate(()=>system.updated_at),backupFeed.updated_at);
  const retainedStamp=backupFeed.updated_at;
  backupFeed={...onlineFeed,updated_at:new Date(feedClock.getTime()+18*60000+8*3600000).toISOString().slice(0,16).replace('T',' ')};
  await page.evaluate(async()=>{await refreshSystem()});
  assert.equal(await page.evaluate(()=>system.updated_at),retainedStamp,'backup newer than primary but older than displayed must not regress snapshot');
  assert.match(await page.locator('#sysStatus').innerText(),/備援尚無較新資料/);
  backupFeed=onlineFeed;
  await page.evaluate(async()=>{await refreshSystem()});
  assert.equal(await page.evaluate(()=>system.updated_at),retainedStamp,'older sources cannot regress displayed snapshot');
  assert.match(await page.locator('#sysStatus').innerText(),/備援尚無較新資料/);
  backupFeed=null;
  await page.route(base+'system.json**',route=>route.fulfill({contentType:'application/json',body:JSON.stringify({...onlineFeed,market:{...onlineFeed.market,mode:'資料過期',stale:true,live_valid:false,historical_readonly:true}})}));
  backupFeed={...onlineFeed,updated_at:new Date(feedClock.getTime()+20*60000+8*3600000).toISOString().slice(0,16).replace('T',' ')};
  const beforeExplicitStale=backupRequests;
  await page.evaluate(async()=>{await refreshSystem()});
  assert.equal(backupRequests,beforeExplicitStale+1,'explicit stale-status primary probes recovered repository data');
  assert.equal(await page.evaluate(()=>system.updated_at),backupFeed.updated_at);
  console.log('PASS explicit stale-status primary selects newer recovered backup');
  await page.unroute(base+'system.json**');
  backupFeed=null;
  await page.clock.setFixedTime(feedClock);
  await page.evaluate(async()=>{await refreshSystem()});
  console.log('PASS stale fast primary selects newer backup and retains newer displayed data');
  let archiveBackups=0;
  for(const name of ['history.json','daily_prices.json']){
    await page.route(base+name+'**',route=>route.fulfill({status:503,body:'unavailable'}));
    await page.route('https://raw.githubusercontent.com/alwaysjei1234-sys/JEI-Stock-Radar/main/remote/'+name+'**',async route=>{
      archiveBackups++;
      await route.fulfill({status:200,contentType:'application/json',body:await fs.readFile(path.join(ROOT,'remote',name),'utf8')});
    });
  }
  await page.waitForFunction(()=>!closeArchiveFetchPending);
  await page.evaluate(()=>{lastCloseArchiveFetchAt=0;refreshCloseArchive()});
  await page.waitForFunction(()=>!closeArchiveFetchPending);
  assert.equal(archiveBackups,2,'both archives must use backup when the primary is unavailable');
  assert.match(await page.locator('#closeArchiveMeta').innerText(),/官方收盤研究/);
  for(const name of ['history.json','daily_prices.json'])await page.unroute(base+name+'**');
  console.log('PASS official close research loads through backup when both primary archives fail');

  // Missing live trades must not leave the whole app empty: dated official
  // research remains readable without becoming today's actionable picks.
  await page.waitForFunction(()=>document.querySelector('#closeArchiveSignals')?.querySelectorAll('.listRow').length>0,null,{timeout:15000});
  assert.match(await page.locator('#closeArchiveMeta').innerText(),/資料日.*不提供今日買賣指令/);
  assert.ok(await page.locator('#closeArchiveSectors .listRow').count()>0,'official close sector comparison remains available');
  assert.ok(await page.locator('#sectorHeatmap .heatTile').count()>0,'dated archive heatmap is not empty');
  assert.doesNotMatch(await page.locator('#closeArchiveSignals').innerText(),/參考區.*防守.*目標/,'archive research must not display a live entry plan');
  // A closed exchange must be labeled as closed, with dated historical-only picks.
  await page.evaluate(()=>{
    window.__marketBeforeClosureTest=system;
    system={...system,data_date:'2026-10-22',risk:{...system.risk,as_of:'2026-10-22'},avoid_chase:[{code:'2468',name:'華經',reason:'2026-10-22漲停追高風險'}],market:{...system.market,
      mode:'最近收盤',stale:true,historical_readonly:true,session_status:'休市',
      session_reason:'光復節補假',next_expected_session:'2026-10-27',
      status_updated_at:'2026-10-26 14:56'}};
    renderSystem();
  });
  assert.match(await page.locator('#riskTime').innerText(),/今日休市.*光復節補假.*2026-10-22/);
  assert.match(await page.locator('#marketState').innerText(),/休市.*最近收盤/);
  assert.match(await page.locator('#liveDiagnostics').textContent(),/本日不產生新選股/);
  assert.match(await page.locator('#avoidChaseList').textContent(),/2468 華經.*追高風險/);
  await page.locator('[data-go="avoidChase"]').first().click();
  assert.equal(await page.locator('#avoidChase').isVisible(),true,'avoid-chase radar must be navigable');
  await page.locator('[data-go="home"]').first().click();
  await page.evaluate(()=>{system=window.__marketBeforeClosureTest;delete window.__marketBeforeClosureTest;renderSystem();});
  await page.waitForFunction(()=>document.querySelector('#jeiPickSync')?.textContent.includes('官方收盤'),null,{timeout:15000});
  assert.equal(await page.locator('#jeiPickDetails').evaluate(el=>el.open),false,'long performance breakdown starts collapsed');
  const pickReport=JSON.parse(await fs.readFile(path.join(ROOT,'remote','pick_validation.json'),'utf8'));
  const matured=Object.values(pickReport.groups).flatMap(group=>Object.entries(group)
    .filter(([days,entry])=>[3,7,15,20,30,40,60].includes(Number(days)) && Number(entry.completed)>0)
    .map(([days,entry])=>({days,completed:String(entry.completed)})));
  assert.ok(matured.length>0,'checked-in report must exercise completed performance rows');
  assert.ok((await page.locator('#jeiPickDetailsSummary').innerText()).includes(`已完成的策略／週期明細（${matured.length} 組）`));
  assert.match(await page.locator('#jeiPickOverview').innerText(),/未到期不列為 0%/);
  assert.equal(await page.locator('#jeiPickRows tr').count(),matured.length,'all completed periods are shown; pending-only periods are excluded');
  assert.deepEqual(await page.locator('#jeiPickRows tr td:nth-child(2)').allTextContents(),matured.map(row=>row.days));
  assert.deepEqual(await page.locator('#jeiPickRows tr td:nth-child(3)').allTextContents(),matured.map(row=>row.completed));
  assert.equal(await page.locator('#hold').isVisible(),false,'personal holdings never exposed on public browser');
  assert.equal(await page.locator('[data-private-only]:visible').count(),0,'owner-only navigation and links stay hidden in visitor edition');
  await page.locator('[data-go="attack"]').first().click();
  await page.locator('#screenPreset').selectOption('all');
  const attackText=await page.locator('#attackList').innerText();
  const hasActionableRows=await page.evaluate(()=>
    (isTrustedFeed()||isRecentCloseObservation())&&Array.isArray(system.attack)&&system.attack.length>0);
  if(hasActionableRows){
    const expectedHeat=await page.evaluate(()=>system.attack
      .filter(row=>typeof row.sector==='string'&&row.sector.trim()&&Number.isFinite(row.sector_score))
      .map(row=>row.sector+'熱度 '+row.sector_score));
    assert.ok(expectedHeat.some(label=>attackText.includes(label))||
      /族群未分類（中性計分）|族群資料未涵蓋/.test(attackText),
      'rendered heat must match the current input sector and measured score');
  }else{
    assert.match(attackText,/未驗證|暫停|沒有符合/,'unverified market must not mint current attack picks');
  }
  assert.doesNotMatch(await page.locator('#attackList').innerText(),/其他熱度 50/,'unmeasured sector heat must not look like a market observation');
  await page.locator('[data-go="home"]').first().click();
  const health=await context.newPage();
  await health.clock.setFixedTime(new Date('2026-11-04T12:55:00+08:00'));
  await health.goto(base+'holding-health.html',{waitUntil:'domcontentloaded'});
  assert.equal(await health.locator('main section').count(),8);
  assert.match(await health.locator('body').innerText(),/免費官方 feed|免費官方資料/);
  assert.match(await health.locator('body').innerText(),/訪客版不顯示個人持股/);
  await health.waitForFunction(()=>/台股資料日/.test(document.querySelector('#researchMarketStatus')?.textContent||''));
  await health.locator('#researchTicker').fill('1101');
  await health.locator('#researchTickerRun').click();
  assert.match(await health.locator('#researchTickerResult').innerText(),/1101 台泥/);
  assert.match(await health.locator('#researchTickerResult').innerText(),/月營收/);
  assert.match(await health.locator('#researchTickerResult').innerText(),/融資餘額/);
  assert.match(await health.locator('#researchTickerResult').innerText(),/官方估值快照/);
  await health.waitForFunction(()=>/6150.*存貨 1645\.831/.test(document.querySelector('#workingCapitalRows')?.textContent||''));
  await health.locator('#workingCapitalRows').locator('..').locator('summary').click();
  assert.match(await health.locator('#workingCapitalRows').innerText(),/查核提醒：存貨/);
  await health.locator('#researchTicker').fill('6150');
  await health.locator('#researchTickerRun').click();
  assert.match(await health.locator('#researchTickerResult').innerText(),/存貨 1645\.831/);
  assert.match(await health.locator('#researchTickerResult').innerText(),/同期間累計營收/);
  assert.match(await health.locator('#researchTickerResult').innerText(),/不保證最新申報/);
  const researchLinks=health.locator('#researchSourceLinks a');
  assert.ok(await researchLinks.count()>=10,'ticker lookup should expose several free source entry points');
  assert.ok((await health.locator('#researchSourceLinks').innerText()).includes('華南永昌'));
  assert.ok((await health.locator('#researchSourceLinks').innerText()).includes('第一金'));
  assert.ok((await health.locator('#researchSourceLinks').innerText()).includes('論壇線索'));
  await health.waitForFunction(()=>/來源版面日期 2026-10-24/.test(document.querySelector('#dailyNewsWatchStatus')?.textContent||''));
  assert.match(await health.locator('#dailyNewsWatchStatus').innerText(),/收錄 8 則焦點/);
  assert.equal(await health.locator('#dailyNewsThemes p').count(),3,'daily finance news themes render on the owner research page');
  assert.ok(await health.locator('#dailyNewsThemes a').count()>=3,'news signals link back to source articles');
  assert.match(await health.locator('#dailyNewsThemes').innerText(),/美股／半導體連動|地緣政治／能源/);
  assert.doesNotMatch(await health.locator('#dailyNewsThemes').innerText(),/原文新聞標題|搬運摘要/,'derived news panel does not republish article text');
  await health.waitForFunction(()=>/已核實 RSS 頻道 8\/8/.test(document.querySelector('#videoWatchStatus')?.textContent||''));
  assert.equal(await health.locator('#videoWatchRows p').count(),2,'latest video metadata appears as a reading queue');
  assert.match(await health.locator('#videoWatchRows').innerText(),/財女珍妮|M觀點/);
  assert.equal(await health.locator('#videoChannelDirectory p').count(),29,'all visible channels from the image are listed');
  assert.ok(await health.locator('#videoWatchRows a').count()>=2,'new video entries link to original YouTube pages');
  assert.match(await health.locator('#videoChannelDirectory').textContent(),/官方來源|搜尋核對/);
  await health.locator('#scenarioPrice').fill('100');
  await health.locator('#scenarioBull').fill('120');
  await health.locator('#scenarioBaseLow').fill('95');
  await health.locator('#scenarioBaseHigh').fill('105');
  await health.locator('#scenarioBear').fill('90');
  await health.locator('#scenarioRun').click();
  assert.match(await health.locator('#scenarioResult').innerText(),/續強觀察 120（20%）/);
  await health.locator('#tradeJournal').fill('2026-10-01,2330,100,110,10\n2026-10-02,2330,100,90,10');
  await health.locator('#journalRun').click();
  assert.match(await health.locator('#journalResult').innerText(),/毛勝率 50%/);
  assert.match(await health.locator('#researchMarketStatus').innerText(),/台股資料日/);
  const healthRequests=[];
  health.on('request',request=>healthRequests.push(request.url()));
  await health.locator('#privatePassphrase').fill('test-private-passphrase-2026');
  await health.locator('#privatePassphraseConfirm').fill('test-private-passphrase-2026');
  await health.locator('#unlockButton').click();
  await health.locator('#ownerVault').waitFor({state:'visible'});
  assert.match(await health.locator('#researchPortfolio').innerText(),/空|解鎖/);
  await health.locator('#holdingCode').fill('2330');
  await health.locator('#holdingName').fill('<img src=x onerror=alert(1)>');
  await health.locator('#holdingCost').fill('100');
  await health.locator('#holdingShares').fill('1000');
  await health.locator('#holdingPrice').fill('110');
  await health.locator('#holdingForm button[type="submit"]').click();
  await health.waitForFunction(()=>/估算損益 10,000/.test(document.querySelector('#holdingSummary')?.textContent||''));
  assert.equal(await health.locator('#holdingRows img').count(),0,'user-entered names render as text, never HTML');
  assert.match(await health.locator('#holdingStatus').innerText(),/本機加密|本機瀏覽器/);
  assert.equal(await health.evaluate(()=>localStorage.getItem('jei-holding-health-private-v1')),null,'legacy plaintext key must be absent after encryption');
  assert.equal(await health.evaluate(()=>{
    const text=localStorage.getItem('jei-holding-health-private-v2')||'';
    return text.includes('2330')||text.includes('onerror')||text.includes('"shares":1000');
  }),false,'stored portfolio must be encrypted, not readable as plaintext');
  assert.equal(await health.evaluate(()=>{
    const text=localStorage.getItem('jei-holding-health-private-v2')||'';
    return text.includes('2026-10-01')||text.includes('2330,100,110,10');
  }),false,'research scenarios and pasted trade journal are not persisted in browser storage');
  for(const id of ['financialEvidence','peerEvidence','catalystFact','catalystInference','catalystRumor']){
    assert.equal(await health.locator('#'+id).count(),0,'public evidence gaps must not require manual data entry');
  }
  assert.match(await health.locator('#researchCatalystStatus').innerText(),/公開新聞來源|原始來源|缺值/);
  await health.locator('#lockHoldings').click();
  assert.match(await health.locator('#researchPortfolio').innerText(),/請先解鎖/);
  await health.locator('#privatePassphrase').fill('test-private-passphrase-2026');
  await health.locator('#unlockButton').click();
  await health.locator('#ownerVault').waitFor({state:'visible'});
  await health.reload({waitUntil:'domcontentloaded'});
  assert.equal(await health.locator('#ownerVault').isVisible(),false,'private view starts locked after reload');
  await health.locator('#privatePassphrase').fill('test-private-passphrase-2026');
  await health.locator('#unlockButton').click();
  await health.locator('#ownerVault').waitFor({state:'visible'});
  assert.match(await health.locator('#holdingRows').innerText(),/2330/,'encrypted local holding unlocks after reload');
  assert.equal(healthRequests.some(url=>{try{return new URL(url).hostname!=='127.0.0.1'}catch{return true}}),false,'private holding page makes no external requests');
  health.once('dialog',dialog=>dialog.dismiss());
  await health.locator('#clearHoldings').click();
  assert.notEqual(await health.evaluate(()=>localStorage.getItem('jei-holding-health-private-v2')),null,'cancelled clear keeps encrypted private holdings');
  health.once('dialog',dialog=>dialog.accept());
  await health.locator('#clearHoldings').click();
  assert.equal(await health.evaluate(()=>localStorage.getItem('jei-holding-health-private-v2')),null);
  assert.equal(await health.locator('#ownerVault').isVisible(),false,'clearing private data returns to locked state');
  await health.close();
  // An actual failed-refresh feed remains dated and cannot emit new reminders.
  const cachedHealth=await context.newPage();
  await cachedHealth.clock.setFixedTime(new Date('2026-11-04T15:00:00+08:00'));
  const cachedFiling=JSON.parse(await fs.readFile(path.join(ROOT,'tests/fixtures/working_capital.json'),'utf8'));
  Object.assign(cachedFiling.records['6150'],{status:'cached',availability:'retained_previous_snapshot',source_revalidated:false,last_checked_at:'2026-11-04T07:00:00Z'});
  await cachedHealth.route('**/working_capital.json',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(cachedFiling)}));
  await cachedHealth.goto(base+'holding-health.html',{waitUntil:'domcontentloaded'});
  await cachedHealth.waitForFunction(()=>/保留前次，非本次驗證/.test(document.querySelector('#workingCapitalRows')?.textContent||''));
  await cachedHealth.locator('#workingCapitalRows').locator('..').locator('summary').click();
  assert.match(await cachedHealth.locator('#workingCapitalRows').innerText(),/存貨 1645\.831/);
  assert.doesNotMatch(await cachedHealth.locator('#workingCapitalRows').innerText(),/查核提醒：/);
  await cachedHealth.waitForFunction(()=>/台股資料日/.test(document.querySelector('#researchMarketStatus')?.textContent||''));
  await cachedHealth.locator('#researchTicker').fill('6150');
  await cachedHealth.locator('#researchTickerRun').click();
  assert.match(await cachedHealth.locator('#researchTickerResult').innerText(),/非本次更新，不產生新查核提醒/);
  await cachedHealth.close();
  // Weekend/holiday research is visible and dated, but no historical trade levels.
  await page.locator('[data-go="attack"]').first().click();
  await page.evaluate(()=>{
    window.__weekendSystemBefore=system;
    window.__weekendTrustedBefore=isTrustedFeed;
    window.__weekendArchiveBefore=isRecentCloseObservation;
    system={...system,
      data_date:'2026-10-16',updated_at:'2026-10-16 17:10',risk:{...system.risk,as_of:'2026-10-16'},
      market:{mode:'今日收盤',stale:false,close_count:1954},
      attack:[{code:'2344',name:'歷史範例股',sector:'測試族群',score:95,price:50,change_pct:5,
        reason:'前次驗證收盤',entry_low:47,entry_high:50,defense:44,target1:55,target2:60}],
      sectors:[{name:'測試族群',score:80,avg_pct:3.5,breadth:67,value_billion:20,leaders:[]}],
      patterns:{data_date:'2026-10-16',status:'ready',coverage:1000,signals:{
        breakout:[{code:'2344',name:'歷史範例股',score:90,price:50}],bollinger:[],vcp:[],sector:[]}}
    };
    if(!window.__weekendArchiveBefore(system,new Date('2026-10-17T23:29:00Z')))
      throw Error('verified Friday close must be readable on Sunday');
    if(window.__weekendTrustedBefore(system,new Date('2026-10-17T23:29:00Z')))
      throw Error('Friday close must not be trusted as Sunday actionable quotes');
    window.isTrustedFeed=()=>false;
    window.isRecentCloseObservation=feed=>window.__weekendArchiveBefore(feed||system,new Date('2026-10-17T23:29:00Z'));
    $('screenScore').value='0';
    renderAttackScreener();renderSectors();renderPatternRadar();
  });
  assert.match(await page.locator('#attackList').innerText(),/歷史收盤觀察榜/);
  assert.match(await page.locator('#attackList').innerText(),/2344 歷史範例股/);
  assert.doesNotMatch(await page.locator('#attackList').innerText(),/參考區|防守 44|目標 55/);
  assert.match(await page.locator('#sectorTop').innerText(),/2026-10-16.*歷史參考/);
  await page.evaluate(()=>{system.market.stale=true;renderAttackScreener();});
  assert.doesNotMatch(await page.locator('#attackList').innerText(),/歷史範例股/);
  await page.evaluate(()=>{
    system=window.__weekendSystemBefore;
    window.isTrustedFeed=window.__weekendTrustedBefore;
    window.isRecentCloseObservation=window.__weekendArchiveBefore;
    $('screenScore').value='75';
    renderSystem();
  });
  console.log('PASS weekend archive UI: historical names visible, live trade levels hidden, stale blocked');

  // The credential form must be usable on phones; verify without any real model call.
  await page.locator('[data-go="settings"]').first().click();
  await page.locator('#settings').waitFor({state:'visible'});
  await page.locator('#aiBackendToken').fill('ci-only-private-token');
  await page.getByRole('button',{name:'儲存連線碼'}).click();
  await page.getByRole('button',{name:'測試連線碼'}).click();
  await page.waitForFunction(()=>document.querySelector('#aiTokenStatus').textContent.includes('已驗證'));
  assert.match(await page.locator('#aiTokenStatus').innerText(),/已驗證/);
  console.log('PASS usable JEI private AI token settings and model-free authorization');
  await page.locator('[data-go="patterns"]').first().click();
  await page.locator('#patterns').waitFor({state:'visible'});
  // Force a deterministic unpublished snapshot; the real daily feed may already be ready.
  await page.evaluate(()=>{system.patterns={status:'insufficient',data_date:system.data_date,signals:{}};renderPatternRadar()});
  assert.match(await page.locator('#patternStatus').innerText(),/尚未可用/,'unpublished strategy feed must not invent candidates');
  await page.evaluate(()=>{
   const d=taipeiDateParts(),today=d.year+'-'+d.month+'-'+d.day;
   // Presentation fixture is deliberately independent of the real current clock;
   // the exchange-close and coverage guard is exercised by deterministic smoke cases.
   window.__trustedFeedBeforeFixture=isTrustedFeed;
   window.isTrustedFeed=feed=>feed?.market?.stale===false&&feed?.market?.mode==='今日收盤'&&Number(feed.market.close_count)>=500;
   system.data_date=today;
   system.market={mode:'今日收盤',stale:false,close_count:1950};
   system.patterns={data_date:today,status:'ready',coverage:1300,signals:{
    breakout:[{code:'2305',name:'測試個股',score:82,price:25,change_pct:2,sector:'測試',reason:'突破測試'}],
    bollinger:[],vcp:[],sector:[]
   }};
   renderPatternRadar();
  });
  assert.match(await page.locator('#patternResults').innerText(),/2305 測試個股/);
  await page.locator('[data-pattern="vcp"]').click();
  assert.match(await page.locator('#patternResults').innerText(),/沒有達標候選/);
  await page.evaluate(()=>{system.market.stale=true;renderPatternRadar()});
  assert.doesNotMatch(await page.locator('#patternResults').innerText(),/2305 測試個股/,'stale feed suppresses strategy results');
  assert.match(await page.locator('#patternStatus').innerText(),/尚未可用/);
  await page.evaluate(()=>{window.isTrustedFeed=window.__trustedFeedBeforeFixture});
  console.log('PASS dated four-strategy radar, switching, no-result and stale suppression');
  await page.locator('[data-go="attack"]').first().click();
  await page.locator('#attack').waitFor({state:'visible'});
  await page.locator('[data-go="chat"]').last().click();
  await page.locator('#chat').waitFor({state:'visible'});
  await page.locator('#chatBox').fill('大盤風險');
  await page.locator('#chatSendBtn').click();
  await page.waitForFunction(()=>document.querySelectorAll('#chatLog .chatMsg.bot').length>=2);
  assert.equal(await page.locator('#chatSendBtn').isEnabled(),true);
  console.log('PASS mobile dashboard, public privacy, screener and local AI chat');

  // Android-WebView-like private fixture: file origin + native bridge, no public portfolio upload.
  const privateContext=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
  await privateContext.setOffline(true);
  const privatePage=await privateContext.newPage(),privateErrors=[];
  privatePage.on('pageerror',error=>privateErrors.push(error.message));
  await privatePage.addInitScript(()=>{
   window.JEINative={
    loadHoldings:()=>JSON.stringify([{code:'2330',name:'測試持股',cost:100,shares:1000}]),
    saveHoldings:()=>{},loadSetting:()=>'',saveSetting:()=>{},getAppVersion:()=>'test',
    getAppVersionCode:()=>36,isOnline:()=>false,refreshSystem:()=>{},refreshMarketData:(codes)=>{window.__scanRequest=JSON.parse(codes);},
    loadRiskEvents:()=>JSON.stringify([{at:'2026-10-14 11:51',type:'holding',title:'JEI 持股盤中風險',detail:'測試 2330｜成交價已驗證'}]),
    testRiskNotification:()=>{window.__testedNativeNotice=true;return '已要求 Android 顯示測試通知，請查看手機通知欄';},
    getRiskNotificationEnabled:()=>window.__nativeRiskEnabled!==false,
    setRiskNotificationEnabled:(enabled)=>{window.__nativeRiskEnabled=enabled;},
    fetchStaticJson:()=>{},checkForUpdates:()=>{},refreshRemoteUI:()=>{},consultAI:()=>{},openUrl:()=>{}
   };
  });
  await privatePage.goto('file://'+path.join(ROOT,'app','src','main','assets','index.html'),{waitUntil:'domcontentloaded'});
  const expectedUi=JSON.parse(await fs.readFile(path.join(ROOT,'remote','update.json'),'utf8')).uiVersion;
  assert.equal(await privatePage.locator('#uiVer').innerText(),'UI '+expectedUi,'offline asset matches published UI version');
  await privatePage.evaluate(()=>{go('hold')});
  await privatePage.locator('#holdAlertPanel').waitFor({state:'visible'});
  assert.equal(await privatePage.locator('#alertLoss').inputValue(),'8','native watch alert defaults to 8% loss');
  assert.equal(await privatePage.locator('#alertGain').inputValue(),'12');
  assert.match(await privatePage.locator('#nativeAlertHistory').textContent(),/JEI 持股盤中風險/);
  assert.match(await privatePage.locator('#nativeAlertHistory').textContent(),/2026-10-14 11:51/);
  await privatePage.locator('#nativeEventPanel').evaluate(el=>el.open=true);
  await privatePage.getByRole('button',{name:'測試手機通知'}).click();
  assert.equal(await privatePage.evaluate(()=>window.__testedNativeNotice),true,'manual diagnostic reaches native bridge');
  assert.match(await privatePage.locator('#nativeTestStatus').innerText(),/已要求 Android 顯示測試通知/);
  console.log('PASS Android native notification manual diagnostic and visible feedback');
  await privatePage.evaluate(()=>{
    // Synthetic ETF, not any user's real private holdings.
    holdings.push({code:'00988B',name:'合成測試債券 ETF',cost:16,shares:1000});
    system.universe=Array.from({length:1900},(_,i)=>({code:String(1000+i)}));
    system.attack=[{code:'2344',name:'測試候選',score:91,price:25}];
    window.tradingWindow=()=>true;
    refreshMarket();
  });
  const requested=await privatePage.evaluate(()=>window.__scanRequest);
  assert.equal(requested[0],'2330','held shares must be prioritised');
  assert.equal(requested[1],'00988B','held bond ETF must be prioritised');
  assert.ok(requested.includes('2344'),'cloud selected candidates are also scanned');
  assert.ok(requested.length<=240,'phone must not fetch all 1900 symbols');
  console.log('PASS Android stock-first bounded quote requests preserve ETF symbol');
  await privatePage.locator('#alertSettings').evaluate(el=>el.open=true);
  await privatePage.locator('#alertEnabled').uncheck();
  await privatePage.getByRole('button',{name:'儲存本機警戒設定'}).click();
  assert.equal(await privatePage.evaluate(()=>window.__nativeRiskEnabled),false,'screen risk toggle must disable native worker');
  await privatePage.locator('#alertEnabled').check();
  await privatePage.getByRole('button',{name:'儲存本機警戒設定'}).click();
  assert.equal(await privatePage.evaluate(()=>window.__nativeRiskEnabled),true,'re-enable background risk worker');
  await privatePage.evaluate(()=>{
   window.isTrustedFeed=()=>true;window.tradingWindowAt=()=>true;
   window.holdingQuoteQuality=()=>({valid:true,label:'測試有效成交'});
   const p=taipeiDateParts(),day=p.year+p.month+p.day;
   system.market={mode:'盤中即時'};system.risk={score:85};system.stock_sectors={'2330':'AI族群'};system.sectors=[{name:'AI族群',score:35}];
   market['2330']={price:91,prev:100,high:107,low:89,quoteDay:day,quoteKind:'last_trade',quoteMinute:700,receivedAt:Date.now()};
   renderHoldings();
  });
  assert.match(await privatePage.locator('#holdAlertList').innerText(),/虧損警戒/);
  assert.match(await privatePage.locator('#quickAlert').innerText(),/盤中警戒 1 檔/);
  assert.match(await privatePage.locator('#pressureList').innerText(),/跌幅擴大且接近日低/);
  assert.match(await privatePage.locator('#pressureList').innerText(),/族群同步偏弱/);
  assert.match(await privatePage.locator('#pressureList').innerText(),/大盤風險共振/);
  assert.match(await privatePage.locator('#quickPressure').innerText(),/弱勢訊號 1 檔/);
  await privatePage.evaluate(()=>{market['2330'].quoteKind='official_close';renderHoldings()});
  assert.doesNotMatch(await privatePage.locator('#holdAlertList').innerText(),/虧損警戒/,'archive close may not trigger in-app alerts');
  assert.doesNotMatch(await privatePage.locator('#pressureList').innerText(),/跌幅擴大且接近日低/,'archive closes cannot trigger intraday pressure');
  assert.deepEqual(privateErrors,[],'native watchlist fixture has no uncaught JavaScript errors');
  await privateContext.close();
  console.log('PASS offline Android bundled UI, private risk alerts and official-close suppression');

  await page.goto(base+'industry_research.html',{waitUntil:'domcontentloaded'});
  await page.waitForFunction(()=>document.querySelector('#status').textContent.includes('來源審核基準日'),{timeout:12000});
  assert.match(await page.locator('h1').innerText(),/未來主流產業/);
  assert.match(await page.locator('#themes').innerText(),/記憶體\/儲存/);
  assert.match(await page.locator('#themes').innerText(),/多機構產業研究佐證/);
  assert.match(await page.locator('#themes').innerText(),/電力\/電網\/基建/);
  assert.match(await page.locator('#themes').innerText(),/研究證據不足/);
  assert.match(await page.locator('#themes').innerText(),/產業展望仍未完成逐家公司基本面驗證/);
  assert.ok((await page.locator('#themes a[href^="https://"]').count())>=5,
            'research scorecard must have direct dated primary source links');
  assert.equal(await page.locator('#themes script').count(),0,
               'research report source strings must not be executable markup');
  console.log('PASS industry research cross-validation: independent sources, dates, caution and no fabricated stock buy');

  await page.goto(base+'cash.html',{waitUntil:'domcontentloaded'});
  await page.locator('#cloudRows tr').first().waitFor({state:'attached',timeout:15000});
  assert.equal(await page.locator('#cloudRows tr').count(),4);
  assert.equal(await page.locator('#cloudEvidenceRows tr').count(),4,'all four strategies expose diagnostic rows');
  assert.equal(await page.locator('#cloudEvidenceRows tr').first().locator('td').count(),7);
  assert.doesNotMatch(await page.locator('#cloudEvidenceRows').textContent(),/NaN|Infinity|undefined/);
  const evidenceFeed=JSON.parse(await fs.readFile(path.join(ROOT,'remote','strategy_performance.json'),'utf8'));
  const stress=evidenceFeed.strategies.fixed5.summary.evidence?.slippage_scenarios?.find(x=>x.slippage_per_side_pct===0.1);
  if(stress) assert.equal(await page.locator('#cloudEvidenceRows tr').first().locator('td').nth(4).textContent(),stress.mean_net_return_pct.toFixed(2)+'%');
  const minimum=evidenceFeed.strategies.fixed5.summary.evidence?.minimum_fee_scenarios?.find(x=>x.minimum_fee_per_side_ntd===20&&x.slippage_per_side_pct===0.1);
  assert.equal(await page.locator('#cloudEvidenceRows tr').first().locator('td').nth(6).textContent(),minimum?minimum.mean_net_return_pct.toFixed(2)+'%':'待驗證');
  assert.equal(await page.locator('#cloudRows tr').first().locator('td').count(),8,'cloud scorecard reports return and drawdown');
  assert.match(await page.locator('#cloudCompare').innerText(),/暫不排名|四策略比較/,'cloud status must state if sample is sufficient');
  assert.match(await page.locator('#cloudKpiStatus').innerText(),/樣本不足|可比較/);
  assert.match(await page.locator('#cloudKpiLeader').innerText(),/暫不排名|固定|移動/);
  assert.match(await page.locator('#cloudStatus').innerText(),/2026-10-13|更新交易日/);
  await page.locator('#scan').click();
  await page.waitForFunction(()=>!document.querySelector('#scanStatus').textContent.includes('尚未載入'));
  console.log('PASS mobile cash page, cloud 4-strategy scoreboard and stock scanning');

  // Stock picking must keep as-of selections immutable, flag incomplete horizons,
  // and never execute candidate labels as untrusted HTML.
  await page.route('**/pick_validation.json?**',route=>route.fulfill({
   status:200,contentType:'application/json',body:JSON.stringify({
    schema:1,mode:'forward_official_close_pick_validation',
    latest_official_day:'2026-10-16',updated_at:'2026-10-18 08:10',
    total_frozen_picks:2,analysis_notes:['不可事後補選贏家'],
    groups:{attack:{
     '3':{completed:1,pending:1,missing_price:0,win_rate_pct:100,avg_estimated_net_pct:5.52,median_estimated_net_pct:5.52,worst_estimated_net_pct:5.52},
     '7':{completed:0,pending:2,missing_price:0,win_rate_pct:null,avg_estimated_net_pct:null,median_estimated_net_pct:null,worst_estimated_net_pct:null}
    }},
    picks:[
     {day:'2026-10-13',group:'attack',rank:1,code:'3017',name:'測試〈script〉',score:95,signal_close:3315,
      outcomes:[{trading_days:3,status:'complete',end_day:'2026-10-16',estimated_net_return_pct:5.52},{trading_days:7,status:'pending'}]},
     {day:'2026-10-13',group:'attack',rank:2,code:'6531',name:'待觀察',score:90,signal_close:882,
      outcomes:[{trading_days:3,status:'pending'},{trading_days:7,status:'pending'}]}
    ]
   })
  }));
  await page.goto(base+'pick_validation.html',{waitUntil:'domcontentloaded'});
  await page.waitForFunction(()=>document.querySelector('#status').textContent.includes('最後報告更新'));
  assert.equal(await page.locator('#asOf').innerText(),'2026-10-16');
  assert.equal(await page.locator('#total').innerText(),'2');
  assert.match(await page.locator('#signalCoverage').innerText(),/完整性未驗證/);
  await page.evaluate(()=>{report.signal_coverage={status:'incomplete',latest_frozen_pick_day:'2026-10-13',latest_sealed_session_day:'2026-10-13',missing_sessions:['2026-10-14','2026-10-15','2026-10-16']};render()});
  assert.match(await page.locator('#signalCoverage').innerText(),/缺少封存/);
  assert.match(await page.locator('#signalCoverage').innerText(),/2026-10-14/);
  assert.match(await page.locator('#signalCoverage').innerText(),/不代表/);
  await page.evaluate(()=>{report.signal_coverage={status:'complete',latest_frozen_pick_day:'2026-10-13',latest_sealed_session_day:'2026-10-16',missing_sessions:[]};render()});
  assert.match(await page.locator('#signalCoverage').innerText(),/封存區間完整/);
  assert.match(await page.locator('#signalCoverage').innerText(),/空名單/);
  assert.match(await page.locator('#comparison').innerText(),/樣本尚未達30筆/);
  assert.match(await page.locator('#pickRows').innerText(),/5.52%/);
  assert.equal(await page.locator('#pickRows script').count(),0,'untrusted pick names are text only');
  await page.locator('#horizon').selectOption('7');
  assert.equal(await page.locator('#sample').innerText(),'0');
  assert.equal(await page.locator('#wins').innerText(),'--');
  assert.match(await page.locator('#pickRows').innerText(),/尚待第 7 個交易日/);
  console.log('PASS forward-only pick validation scorecard: 3-day complete, 7-day pending, no HTML injection');

  await page.goto(base+'index.html',{waitUntil:'domcontentloaded'});
  await page.waitForFunction(()=>typeof systemFetchPending!=='undefined'&&!systemFetchPending);
  await page.evaluate(()=>{
    system={data_date:'2026-11-03',universe:[{code:'6150',name:'測試<img src=x>'}],market:{live_valid:false,no_new_picks:true,partial_live:{complete:false,quotes:[{code:'6150',price:72.9,quote_time:'2026-11-04 09:59:00'}]}}};
    renderPartialQuotes(new Date('2026-11-04T10:00:00+08:00'));
  });
  assert.equal(await page.locator('#partialQuotesPanel').isVisible(),true);
  assert.match(await page.locator('#partialQuotes').innerText(),/6150.*72.9/);
  assert.equal(await page.locator('#partialQuotes img').count(),0);
  assert.match(await page.locator('#partialQuotesNote').innerText(),/暫停新選股/);
  await page.evaluate(()=>renderPartialQuotes(new Date('2026-11-04T10:10:01+08:00')));
  assert.equal(await page.locator('#partialQuotesPanel').isVisible(),false);
  console.log('PASS partial quote panel: dated prices, text-only names and automatic expiry');

  await page.goto(base+'paper.html',{waitUntil:'domcontentloaded'});
  await page.locator('h1').waitFor({state:'visible'});
  assert.match(await page.locator('h1').innerText(),/當沖/);
  console.log('PASS mobile day-trading simulation page is separate');
  assert.deepEqual(errors,[],'uncaught browser JavaScript errors');
  }finally{await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1}).finally(async()=>{await close()});
