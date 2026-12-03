// Independent dated daily close recovery, never an intraday price or signal.
// Latest official TWSE/TPEx OpenAPI files must match the requested session.
function parseOfficial(tw,otc,day){
 const validDay=d=>typeof d==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(d)&&Number.isFinite(Date.parse(d+"T00:00:00Z"))&&new Date(Date.parse(d+"T00:00:00Z")).toISOString().slice(0,10)===d;
 if(!validDay(day))throw Error("invalid expected date");
 const normalize=d=>{let s=String(d??"").replace(/[\/-]/g,"");if(/^\d{7}$/.test(s))s=String(+s.slice(0,3)+1911)+s.slice(3);return /^\d{8}$/.test(s)?s.slice(0,4)+"-"+s.slice(4,6)+"-"+s.slice(6):null};
 const parseNumber=v=>{const s=String(v??"").trim().replace(/,/g,"");return /^\d+(?:\.\d+)?$/.test(s)&&Number.isFinite(+s)&&+s>0?+s:null};
 const prices={},markets={},actions={},counts={TWSE:0,TPEX:0},excluded={TWSE:0,TPEX:0},changeFields={TWSE:0,TPEX:0};
 for(const [market,list] of [["TWSE",tw],["TPEX",otc]]){
  if(!Array.isArray(list)||!list.length)throw Error(market+" no rows");
  for(const row of list){if(!row||typeof row!=="object")throw Error(market+" bad row");
   const code=String(market==="TWSE"?row.Code??"":row.SecuritiesCompanyCode??row.Code??row.SecuritiesCode??"").trim();
   if(!/^[1-9]\d{3}$/.test(code))continue;
   if(normalize(row.Date)!==day)throw Error(market+" wrong session");
   const rawChange=market==="TWSE"?row.Change:row.Change??row.ChangeAmount; if(rawChange!==null&&rawChange!==undefined&&String(rawChange).trim()!=="")changeFields[market]++;
   const note=String(rawChange??"").replace(/<[^>]+>/g,"").replace(/\s/g,"");const action=note.includes("除權息")||note.includes("除權")&&note.includes("除息")?"除權息":note.includes("除權")?"除權":note.includes("除息")?"除息":null;
   const price=parseNumber(market==="TWSE"?row.ClosingPrice:row.Close??row.ClosingPrice);
   if(price===null){excluded[market]++;continue}
   if(Object.hasOwn(prices,code))throw Error("duplicate symbol "+code);
   prices[code]=price;markets[code]=market;counts[market]++;if(action)actions[code]=action;
  }
  if(counts[market]<500)throw Error(market+" insufficient coverage");
 }
 return {day,prices,markets,counts,excluded,actions,changeFields};
}
function reply(res,status,obj,cache=false){res.statusCode=status;res.setHeader('Content-Type','application/json; charset=utf-8');res.setHeader('Cache-Control',cache?'public, max-age=60, s-maxage=180':'no-store');res.end(JSON.stringify(obj))}
async function get(url){const r=await fetch(url,{headers:{Accept:'application/json'},signal:AbortSignal.timeout(7500),redirect:'error'});if(!r.ok)throw Error('official HTTP '+r.status);const body=await r.text();if(body.length>4000000)throw Error('oversized data');return JSON.parse(body)}
module.exports=async function(req,res){
 if(req.method!=='GET')return reply(res,405,{ok:false,error:'GET only'});
 const day=req.query?.day,today=new Date(Date.now()+8*3600000).toISOString().slice(0,10);
 if(typeof day!=='string'||!/^20\d{2}-\d{2}-\d{2}$/.test(day)||!Number.isFinite(Date.parse(day+'T00:00:00Z'))||new Date(Date.parse(day+'T00:00:00Z')).toISOString().slice(0,10)!==day||day>=today||Date.parse(today)-Date.parse(day)>7*86400000)return reply(res,400,{ok:false,error:'historical session within 7 days required'});
 try{const [tw,otc]=await Promise.all([get('https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL'),get('https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes')]);const x=parseOfficial(tw,otc,day);return reply(res,200,{ok:true,kind:'official_daily_close',source:'TWSE STOCK_DAY_ALL + TPEx tpex_mainboard_quotes',checked_at:new Date().toISOString(),actionable:false,...x},true)}catch(e){return reply(res,503,{ok:false,error:'shared official close not verified',detail:String(e.message).slice(0,120)})}
};
module.exports.parseOfficial=parseOfficial;
