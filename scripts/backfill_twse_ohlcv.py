"""Stage bounded official TWSE OHLCV for the current pattern watchlist.

Never fabricates candles. Missing/failed months remain absent, and the daily
feed's strict close reconciliation decides whether a chart may be published.
"""
import argparse
import json
import time
from datetime import date
from pathlib import Path
from scripts.fetch_twse_history import fetch_month


def target_months(asof, depth=3):
    year, month=asof.year,asof.month
    months=[]
    if type(depth) is not int or not 3<=depth<=6:
        raise ValueError('month depth must be 3..6')
    for offset in range(depth-1,-1,-1):
        total=year*12+(month-1)-offset
        months.append(f"{total//12:04d}{total%12+1:02d}")
    return months


def month_state(path, code, month, asof, needed):
    """Scheduling only. The publication validator still verifies official prices."""
    if not path.exists():
        return "missing"
    try:
        old=json.loads(path.read_text(encoding="utf-8"))
        if not (old.get("code")==code and old.get("market")=="TWSE"
                and old.get("adjusted_for_corporate_actions") is False
                and old.get("ohlcv_units",{}).get("volume")=="shares"
                and isinstance(old.get("ohlcv"),list) and old["ohlcv"]):
            return "blocked"
        present={c.get("date") for c in old["ohlcv"]}
        latest=max((str(d or "") for d in present),default="")
        if needed<=present and (month!=asof.strftime("%Y%m") or latest>=asof.isoformat()):
            return "complete"
        return "refresh"
    except (OSError,ValueError,AttributeError,TypeError):
        return "blocked"


def select_codes(codes, months, output_dir, asof, required_dates, max_codes):
    """Finish near-ready histories while reserving a lane for undercovered names.

    Complete or manually blocked symbols cannot consume a request slot.
    The original per-run request budget and rate limits are unchanged.
    """
    if not codes:
        return []
    start=asof.toordinal()%len(codes)
    rotated=codes[start:]+codes[:start]
    progress=[]
    for code in rotated:
        states=[month_state(output_dir/f"{code}-{month}.json",code,month,asof,
                            required_dates.get((code,month),set())) for month in months]
        requests=sum(x in ("missing","refresh") for x in states)
        if not requests:
            continue
        progress.append((code,states.count("complete"),states.count("blocked"),requests))
    # Alternate three completion slots with one exploration slot. Ties retain
    # the calendar rotation, and already-selected names are removed.
    finishing=sorted(progress,key=lambda x:(x[2]>0,-x[1],x[3]))
    exploring=sorted(progress,key=lambda x:(x[2]>0,x[1],x[3]))
    selected=[]
    while len(selected)<max_codes:
        lane=exploring if len(selected)%4==3 else finishing
        candidate=next((x[0] for x in lane if x[0] not in selected),None)
        if candidate is None:
            break
        selected.append(candidate)
    return selected


def run(system_path, output_dir, max_codes=8, pause=4, depth=3, max_requests=36):
    if not 1<=max_requests<=36 or pause<3:
        raise ValueError('request cap 1..36; pause >=3 seconds')
    attempted=0
    system=json.loads(Path(system_path).read_text(encoding="utf-8"))
    patterns=system.get("patterns",{})
    if patterns.get("status")!="ready":
        print("Pattern feed not ready; no downloads")
        return 0
    asof=date.fromisoformat(patterns["data_date"])
    # Pattern signals cover both exchanges, but STOCK_DAY serves TWSE only.
    # Resolve identity from the same published official universe before the
    # bounded selection; missing/conflicting markets must not consume requests.
    markets={}
    for row in system.get("universe",[]):
        if isinstance(row,dict):
            markets.setdefault(str(row.get("code","")),set()).add(row.get("market"))
    required_dates={}
    for rows in patterns.get("signals",{}).values():
        for row in rows:
            code=str(row.get("code",""))
            for observed in row.get("close_series",[]):
                try:
                    day=date.fromisoformat(observed["date"])
                except (KeyError,TypeError,ValueError):
                    continue
                if day<=asof:
                    required_dates.setdefault((code,day.strftime("%Y%m")),set()).add(day.isoformat())
    codes=[]
    for rows in patterns.get("signals",{}).values():
        for row in rows:
            code=str(row.get("code",""))
            if (len(code)==4 and code.isdigit() and code not in codes
                    and markets.get(code)=={"TWSE"}):
                codes.append(code)
    output_dir=Path(output_dir)
    output_dir.mkdir(parents=True,exist_ok=True)
    fetched=0
    months=target_months(asof,depth)
    codes=select_codes(codes,months,output_dir,asof,required_dates,max_codes)
    print(json.dumps({"status":"backfill_plan","data_date":asof.isoformat(),
                      "watchlist_codes":len(set(str(row.get("code",""))
                          for rows in patterns.get("signals",{}).values() for row in rows)),
                      "selected_codes":codes,"months":target_months(asof,depth),"max_requests":max_requests},
                     ensure_ascii=False))
    for code in codes:
        for month in target_months(asof,depth):
            path=output_dir/f"{code}-{month}.json"
            refresh=False
            if path.exists():
                try:
                    old=json.loads(path.read_text(encoding="utf-8"))
                    good=(old.get("code")==code and old.get("market")=="TWSE"
                          and old.get("adjusted_for_corporate_actions") is False
                          and old.get("ohlcv_units",{}).get("volume")=="shares"
                          and isinstance(old.get("ohlcv"),list) and len(old["ohlcv"])>0)
                    if good:
                        # The current month grows after each official close.
                        # A valid cached file can still be one trading day stale.
                        latest=max((str(c.get("date","")) for c in old["ohlcv"]),default="")
                        needed=required_dates.get((code,month),set())
                        present={c.get("date") for c in old["ohlcv"]}
                        # A file fetched mid-month stays incomplete after month-end.
                        # Use only already observed signal dates, never guessed sessions.
                        if (needed<=present and
                                (month!=asof.strftime("%Y%m") or latest>=asof.isoformat())):
                            print("Existing official OHLCV file:",path)
                            continue
                        print("Refresh incomplete official month:",path,"latest",latest)
                        refresh=True
                except (OSError,ValueError,AttributeError):
                    pass
                if not refresh:
                    print("Existing invalid file; preserving for manual review:",path)
                    continue
            if attempted>=max_requests:
                print('Bounded request cap reached',attempted)
                return fetched
            if attempted:time.sleep(pause)
            attempted+=1
            try:
                result=fetch_month(code,month)
                if refresh:
                    latest_new=max((str(c.get("date","")) for c in result.get("ohlcv",[])),default="")
                    needed=required_dates.get((code,month),set())
                    present_new={c.get("date") for c in result.get("ohlcv",[])}
                    if not needed<=present_new:
                        print("Official response still missing observed sessions; preserving:",path)
                        continue
                    if latest_new<latest:
                        print("Official response older than cache; preserving:",path)
                        continue
                    temp=path.with_suffix(".tmp")
                    with temp.open("w",encoding="utf-8") as stream:
                        json.dump(result,stream,ensure_ascii=False,separators=(",",":"))
                    temp.replace(path)
                else:
                    with path.open("x",encoding="utf-8") as stream:
                        json.dump(result,stream,ensure_ascii=False,separators=(",",":"))
                fetched+=1
                print("Saved",path)
            except Exception as exc:
                print("TWSE month unavailable",code,month,type(exc).__name__,str(exc)[:160])
    return fetched


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--system",type=Path,default=Path("remote/system.json"))
    parser.add_argument("--output-dir",type=Path,default=Path("data/twse_ohlcv"))
    parser.add_argument("--max-codes",type=int,default=8)
    parser.add_argument("--pause",type=float,default=4)
    parser.add_argument("--depth",type=int,default=3)
    parser.add_argument("--max-requests",type=int,default=36)
    args=parser.parse_args()
    if not 1<=args.max_codes<=12 or args.pause<3 or not 3<=args.depth<=6 or not 1<=args.max_requests<=36:
        parser.error("max-codes 1..12; pause >=3 seconds; depth 3..6; max-requests 1..36")
    main_count=run(args.system,args.output_dir,args.max_codes,args.pause,args.depth,args.max_requests)
    print("Fetched",main_count,"official monthly files")

if __name__=="__main__":main()
