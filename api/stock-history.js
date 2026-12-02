// Bounded, explicitly requested, listed-stock historical OHLCV only. No credentials.
function parseMonth(payload,code,month,cutoff){
  if(!payload||payload.stat!=="OK"||!Array.isArray(payload.fields)||!Array.isArray(payload.data)||typeof payload.title!=="string"||!new RegExp("(?:^|\\D)"+code+"(?:\\D|$)").test(payload.title))throw Error("TWSE response not confirmed for requested symbol");
  const labels=["日期","成交股數","開盤價","最高價","最低價","收盤價"],ix=labels.map(k=>payload.fields.indexOf(k));
  if(ix.some(i=>i<0)||new Set(ix).size!==ix.length)throw Error("TWSE fields missing");
  const number=(x)=>{if(typeof x!=="string"&&typeof x!=="number")return null;const s=String(x).trim().replace(/,/g,"");return /^\d+(?:\.\d+)?$/.test(s)&&Number.isFinite(Number(s))?Number(s):null};
  const rows=[],seen=new Set();let excluded=0,afterCutoff=0;
  for(const row of payload.data){
    if(!Array.isArray(row))throw Error("TWSE row invalid");
    const m=String(row[ix[0]]).match(/^(\d{3})\/(\d{2})\/(\d{2})$/);if(!m)throw Error("TWSE date invalid");
    const day=String(Number(m[1])+1911)+"-"+m[2]+"-"+m[3];
    if(!day.startsWith(month+"-")||!Number.isFinite(Date.parse(day+"T00:00:00Z"))||new Date(day+"T00:00:00Z").toISOString().slice(0,10)!==day||seen.has(day))throw Error("TWSE date mismatch or duplicate");
    seen.add(day);if(day>cutoff){afterCutoff++;continue}
    const [volume,open,high,low,close]=ix.slice(1).map(i=>number(row[i]));
    if([volume,open,high,low,close].some(x=>x===null)||!Number.isSafeInteger(volume)||volume<=0||low<=0||high<Math.max(open,close)||low>Math.min(open,close)){excluded++;continue}
    rows.push({day,open,high,low,close,volume});
  }
  rows.sort((a,b)=>a.day.localeCompare(b.day));if(!rows.length)throw Error("TWSE no usable trades");
  return {rows,excluded,after_cutoff:afterCutoff};
}
function reply(res,status,data,cache=false){res.statusCode=status;res.setHeader('Content-Type','application/json; charset=utf-8');res.setHeader('Cache-Control',cache?'public, max-age=300, s-maxage=3600':'no-store');res.end(JSON.stringify(data))}
module.exports=async function(req,res){
 if(req.method!=='GET')return reply(res,405,{ok:false,error:'GET only'});
 const code=req.query?.code,month=req.query?.month,cutoff=req.query?.cutoff;
 if(typeof code!=='string'||!/^\d{4,6}[A-Z]?$/.test(code)||typeof month!=='string'||!/^20\d{2}-(0[1-9]|1[0-2])$/.test(month)||typeof cutoff!=='string'||!/^20\d{2}-\d{2}-\d{2}$/.test(cutoff)||!Number.isFinite(Date.parse(cutoff+'T00:00:00Z'))||new Date(cutoff+'T00:00:00Z').toISOString().slice(0,10)!==cutoff)return reply(res,400,{ok:false,error:'invalid code/month/cutoff'});
 const today=new Date(Date.now()+8*3600000).toISOString().slice(0,10);
 if(cutoff>=today||month>cutoff.slice(0,7)||month<'2010-01')return reply(res,400,{ok:false,error:'only historical dates strictly before Taipei today'});
 const url=new URL('https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY');url.searchParams.set('response','json');url.searchParams.set('date',month.replace('-','')+'01');url.searchParams.set('stockNo',code);
 try{
  const response=await fetch(url,{signal:AbortSignal.timeout(6500),redirect:'error',headers:{Accept:'application/json'}});
  if(!response.ok)throw Error('TWSE HTTP '+response.status);
  const body=await response.text();if(body.length>200000)throw Error('TWSE response too large');
  const result=parseMonth(JSON.parse(body),code,month,cutoff);
  return reply(res,200,{ok:true,source:'TWSE STOCK_DAY',code,month,cutoff,adjusted:false,...result},true);
 }catch(e){return reply(res,502,{ok:false,error:'TWSE history unavailable or not validated'})}
};
module.exports.parseMonth=parseMonth;
