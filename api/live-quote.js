// Independent, single-symbol exchange execution; never supplies market-wide signals.
function parseQuote(payload,code,market,now){
 const ex=market==="TWSE"?"tse":market==="TPEX"?"otc":null;
 if(!ex||!payload||payload.rtcode!=="0000"||!Array.isArray(payload.msgArray))throw Error("MIS invalid envelope");
 const local=new Date(now+8*3600000).toISOString(),day=local.slice(0,10).replace(/-/g,""),clock=local.slice(11,19);
 if(clock<"09:00:00"||clock>="13:30:00"||[0,6].includes(new Date(now+8*3600000).getUTCDay()))throw Error("outside regular session");
 const number=x=>{if(typeof x!=="string"&&typeof x!=="number")return null;const s=String(x);return /^\d+(?:\.\d+)?$/.test(s)&&Number.isFinite(Number(s))&&Number(s)>0?Number(s):null};
 const time=x=>typeof x==="string"&&/^(?:09|1[0-3]):[0-5]\d:[0-5]\d$/.test(x)&&x<="13:30:00";
 const rows=payload.msgArray.filter(x=>x&&x.c===code&&x.ex===ex&&x.ch===code+".tw");
 if(!rows.length)throw Error("MIS identity mismatch");
 const verified=[];
 for(const row of rows){
  if(row.d!==day||!time(row.t))throw Error("MIS wrong date or time");
  let price=number(row.z),at=row.t;
  if(price===null){const t=row.trade;if(![null,undefined,"","-"].includes(row.z)||!t||t.d!==undefined&&t.d!==day||!time(t.t)||t.t>row.t||number(t.v)===null||number(t.z)===null)throw Error("MIS no valid execution");price=number(t.z);at=t.t}
  const prev=number(row.y),stamp=Date.parse(local.slice(0,10)+"T"+at+"+08:00"),age=(now-stamp)/1000;
  if(prev===null||age< -5||age>600)throw Error("MIS stale execution or missing reference");
  verified.push({code,market,day:local.slice(0,10),trade_at:local.slice(0,10)+"T"+at+"+08:00",price,previous_close:prev});
 }
 if(new Set(verified.map(x=>JSON.stringify(x))).size!==1)throw Error("MIS conflicting executions");
 return {...verified[0],checked_at:new Date(now).toISOString(),source:"TWSE MIS",quality:"single_source_execution"};
}
function reply(res,status,data){res.statusCode=status;res.setHeader("Content-Type","application/json; charset=utf-8");res.setHeader("Cache-Control","no-store");res.end(JSON.stringify(data))}
module.exports=async function(req,res){
 if(req.method!=="GET")return reply(res,405,{ok:false,error:"GET only"});
 const code=req.query?.code,market=req.query?.market;
 if(typeof code!=="string"||!/^\d{4,6}[A-Z]?$/.test(code)||!["TWSE","TPEX"].includes(market))return reply(res,400,{ok:false,error:"invalid symbol or exchange"});
 const local=new Date(Date.now()+8*3600000),t=local.toISOString().slice(11,19);
 if(t<"09:00:00"||t>="13:30:00"||[0,6].includes(local.getUTCDay()))return reply(res,409,{ok:false,error:"outside regular session"});
 const url=new URL("https://mis.twse.com.tw/stock/api/getStockInfo.jsp");url.searchParams.set("ex_ch",(market==="TWSE"?"tse_":"otc_")+code+".tw");url.searchParams.set("json","1");url.searchParams.set("delay","0");url.searchParams.set("_",String(Date.now()));
 try{const r=await fetch(url,{headers:{Accept:"application/json","User-Agent":"Mozilla/5.0 JEI-Stock-Radar","Referer":"https://mis.twse.com.tw/stock/index.jsp"},redirect:"error",signal:AbortSignal.timeout(6500)});if(!r.ok)throw Error("MIS HTTP "+r.status);const body=await r.text();if(body.length>100000)throw Error("oversize MIS response");return reply(res,200,{ok:true,...parseQuote(JSON.parse(body),code,market,Date.now())})}catch(e){return reply(res,503,{ok:false,error:"MIS quote unavailable or rejected",detail:String(e.message).slice(0,100)})}
};
module.exports.parseQuote=parseQuote;
