"""Fixed wave hypotheses on cached TWSE candles. Diagnostic, not OOS or live advice."""
import argparse
import json
import math
import re
import statistics
from collections import defaultdict
from datetime import date
from pathlib import Path

from tools.jei_technical_candidate import ema, signal
from scripts.corporate_actions import validated_actions, actions_between

RULE_VERSION = "wave-diagnostic-v3-20261202"
POLICIES = ("rising_ma20_control", "existing_macd_bb_ma20", "early_kd_confirmation", "ma20_pullback_reentry")
HORIZONS = (3, 7)
EXIT_POLICIES = ("close_below_ma20_next_open", "close_loss_5pct_next_open")
WARMUP = 65
COST = 0.00785  # full round-trip indicative fee/tax/slippage; no broker fills
SOURCE = "TWSE STOCK_DAY fetched via HTTPS; corporate actions not adjusted"


def number(v):
    return type(v) in (int, float) and math.isfinite(v) and v > 0


def valid_day(s):
    try:
        return type(s) is str and date.fromisoformat(s).isoformat() == s
    except ValueError:
        return False


def validate_month(path, payload, cutoff):
    match = re.fullmatch(r"(\d{4})-(\d{6})\.json", path.name)
    if (not match or not isinstance(payload, dict) or payload.get("code") != match[1]
            or payload.get("market") != "TWSE" or payload.get("source") != SOURCE
            or payload.get("adjusted_for_corporate_actions") is not False
            or payload.get("ohlcv_units") != {"price": "TWD per share", "volume": "shares"}
            or not isinstance(payload.get("ohlcv"), list) or not payload["ohlcv"]):
        raise ValueError("invalid source metadata")
    rows = {}
    for c in payload["ohlcv"]:
        day = c.get("date")
        if not valid_day(day) or day.replace("-", "")[:6] != match[2] or day in rows:
            raise ValueError("invalid or duplicate session")
        if not all(number(c.get(k)) for k in ("open", "high", "low", "close")):
            raise ValueError("invalid OHLC")
        if not c["low"] <= min(c["open"], c["close"]) <= max(c["open"], c["close"]) <= c["high"]:
            raise ValueError("invalid candle geometry")
        if type(c.get("volume")) is not int or c["volume"] < 0:
            raise ValueError("invalid volume")
        rows[day] = dict(c)
    return match[1], {d: c for d, c in rows.items() if d <= cutoff}


def kd(rows):
    k = d = 50.0
    result = []
    for i in range(len(rows)):
        if i < 8:
            result.append((None, None))
            continue
        window = rows[i-8:i+1]
        low, high = min(x["low"] for x in window), max(x["high"] for x in window)
        rsv = 50.0 if high == low else (rows[i]["close"]-low)/(high-low)*100
        k = (2*k+rsv)/3
        d = (2*d+k)/3
        result.append((k,d))
    return result


def wave_details(rows):
    if len(rows) < WARMUP:
        raise ValueError("need_65_bars")
    prices = [r["close"] for r in rows]
    existing = signal(prices)
    fast, slow = ema(prices, 12), ema(prices, 26)
    dif = [a-b for a,b in zip(fast,slow)]
    hist = [a-b for a,b in zip(dif,ema(dif,9))]
    recent_cross = any(hist[i-1] <= 0 < hist[i] for i in range(len(hist)-5,len(hist)))
    ma = statistics.fmean(prices[-20:])
    old_ma = statistics.fmean(prices[-21:-1])
    kds = kd(rows)
    pk,pd = kds[-2]
    k,d = kds[-1]
    cross = pk <= pd and k > d
    rising = prices[-1] > ma > old_ma
    extension = prices[-1]/ma-1
    daily = prices[-1]/prices[-2]-1
    no_chase = 0 <= extension <= .05 and daily <= .05
    bb = existing["conditions"]["bollinger_width_expanding"]
    touch = .98*ma <= rows[-1]["low"] <= 1.02*ma
    early = rising and bb and hist[-1]>0 and recent_cross and cross and k<50 and d<50 and no_chase
    pullback = rising and hist[-1]>0 and touch and cross and 40<=k<=60 and 40<=d<=60 and no_chase
    flags = {"rising_ma20_control": rising, "existing_macd_bb_ma20": existing["candidate"],
             "early_kd_confirmation": early, "ma20_pullback_reentry": pullback}
    # Sequential funnels measure bottlenecks without tuning thresholds on outcomes.
    early_steps = (("rising_ma20", rising), ("positive_macd", hist[-1]>0),
                   ("recent_cross", recent_cross), ("bb_expansion", bb),
                   ("kd_cross", cross), ("kd_below_50", k<50 and d<50),
                   ("no_chase", no_chase))
    pullback_steps = (("rising_ma20", rising), ("positive_macd", hist[-1]>0),
                      ("ma20_touch", touch), ("kd_cross", cross),
                      ("kd_40_60", 40<=k<=60 and 40<=d<=60),
                      ("no_chase", no_chase))
    return flags, {"early_kd_confirmation": early_steps, "ma20_pullback_reentry": pullback_steps}


def wave_flags(rows):
    return wave_details(rows)[0]


def cohort_summary(values):
    if not values:
        return {"n": 0, "average_net_pct": None, "median_net_pct": None,
                "positive_pct": None, "worst_net_pct": None}
    return {"n": len(values), "average_net_pct": round(statistics.fmean(values),3),
            "median_net_pct": round(statistics.median(values),3),
            "positive_pct": round(100*sum(v>0 for v in values)/len(values),2),
            "worst_net_pct": round(min(values),3)}


def matched_daily_comparison(selected, control):
    """Equal-weight signal-day comparison versus eligible same-day control.
    Overlapping outcomes and selected watchlist prevent causal/OOS claims.
    """
    common = sorted(set(selected)&set(control))
    excess = [statistics.fmean(selected[d])-statistics.fmean(control[d]) for d in common
              if selected[d] and control[d]]
    return {"matched_signal_days": len(excess),
            "average_daily_excess_pct_points": round(statistics.fmean(excess),3) if excess else None,
            "positive_excess_days_pct": round(100*sum(x>0 for x in excess)/len(excess),2) if excess else None,
            "independent_oos": False}


def path_outcome(rows, span):
    """Hypothetical next-open entry: adverse/favorable extremes are not fills."""
    entry = rows[span[0]]["open"]
    exit_ = rows[span[-1]]["close"]
    return (100*(exit_/entry-1-COST),
            100*(min(rows[d]["low"] for d in span)/entry-1),
            100*(max(rows[d]["high"] for d in span)/entry-1))


def compare_exit_paths(rows, window, span):
    """Fixed close-confirmed exits; execution assumption is the *next* session open.
    Compare only the exact completed baseline cohorts. No intraday stop-fill claim.
    """
    if len(window) < 20 or not span:
        raise ValueError("exit_requires_warmup_and_completed_span")
    entry = rows[span[0]]["open"]
    fixed_exit = rows[span[-1]]["close"]
    baseline = 100*(fixed_exit/entry-1-COST)
    history = [rows[d]["close"] for d in window]
    results = {}
    for i, day in enumerate(span):
        price = rows[day]["close"]
        history.append(price)
        ma20 = statistics.fmean(history[-20:])
        triggers = {"close_below_ma20_next_open": price < ma20,
                    "close_loss_5pct_next_open": price <= entry*.95}
        if i+1 >= len(span):
            break  # no next open within the fixed horizon
        for policy, fired in triggers.items():
            if fired and policy not in results:
                exit_day = span[i+1]
                exit_price = rows[exit_day]["open"]
                net = 100*(exit_price/entry-1-COST)
                results[policy] = {"net":net,"excess":net-baseline,
                                   "early_exit":True,"sessions_held":i+2,
                                   "trigger_day":day,"exit_day":exit_day}
    for policy in EXIT_POLICIES:
        if policy not in results:
            results[policy] = {"net":baseline,"excess":0.0,"early_exit":False,
                               "sessions_held":len(span),"trigger_day":None,"exit_day":span[-1]}
    return results


def summarize_exits(observations):
    n = len(observations)
    base = cohort_summary([x["net"] for x in observations])
    base.update(early_exit_count=sum(x["early_exit"] for x in observations),
                average_excess_vs_fixed_hold_pct_points=round(statistics.fmean(x["excess"] for x in observations),3) if n else None,
                improved_outcomes=sum(x["excess"]>0 for x in observations),
                worsened_outcomes=sum(x["excess"]<0 for x in observations),
                average_sessions_held=round(statistics.fmean(x["sessions_held"] for x in observations),2) if n else None,
                same_completed_cohort=True,
                executable_fill_verified=False)
    return base


def read_candles(directory, cutoff):
    result = defaultdict(dict)
    bad = set()
    files = sorted(Path(directory).glob("????-??????.json"))
    for path in files:
        code = path.name.split("-")[0]
        try:
            _, month = validate_month(path,json.loads(path.read_text(encoding="utf-8")),cutoff)
            if set(month)&set(result[code]):
                raise ValueError("duplicate candle")
            result[code].update(month)
        except (ValueError,TypeError,KeyError,AttributeError,OSError):
            bad.add(code)
    return {c:r for c,r in result.items() if c not in bad}, len(files), sorted(bad)


def study(archive, candles, cutoff):
    if (not valid_day(cutoff) or archive.get("schema") != 1
            or archive.get("kind") != "official_daily_close" or not isinstance(archive.get("days"),dict)):
        raise ValueError("invalid official archive")
    official = {d:p for d,p in archive["days"].items() if valid_day(d) and d<=cutoff and isinstance(p,dict)}
    if not official or max(official)!=cutoff:
        raise ValueError("cutoff not anchored to official close archive")
    actions=validated_actions(archive)
    calendar=sorted(set(official)|{d for rows in candles.values() for d in rows if d<=cutoff})
    data_days=sorted(official)
    metrics={k:{str(h):{"selected":0,"pending":0,"excluded_action":0,"missing":0,"returns":[],"days":set()} for h in HORIZONS} for k in POLICIES}
    funnels = defaultdict(lambda: defaultdict(int))
    eligible_by_day = defaultdict(int)
    outcomes_by_policy = {k:{str(h):defaultdict(list) for h in HORIZONS} for k in POLICIES}
    adverse_by_policy = {k:{str(h):[] for h in HORIZONS} for k in POLICIES}
    favorable_by_policy = {k:{str(h):[] for h in HORIZONS} for k in POLICIES}
    exit_observations = {k:{str(h):{e:[] for e in EXIT_POLICIES} for h in HORIZONS} for k in POLICIES}
    rejected_conflicts=[]
    covered=set()
    examined=0
    warmup_rejected=0
    action_rejected=0
    for code,rows in sorted(candles.items()):
        if not re.fullmatch(r"[1-9]\d{3}",code):
            continue
        if any(d in official and code in official[d] and
               (not number(official[d][code]) or abs(c["close"]-official[d][code])>.005)
               for d,c in rows.items() if d<=cutoff):
            rejected_conflicts.append(code)
            continue
        for i,day in enumerate(calendar):
            if day not in official or code not in official[day] or day not in rows:
                continue
            window=calendar[i-WARMUP+1:i+1] if i>=WARMUP-1 else []
            if len(window)!=WARMUP or any(d not in rows for d in window):
                warmup_rejected+=1
                continue
            if actions_between(actions,code,window[0],day):
                action_rejected+=1
                continue
            # Refuse unknown corporate-action adjustment; the archive flags
            # only observed actions, not a comprehensive ex-rights calendar.
            covered.add(code)
            examined+=1
            eligible_by_day[day] += 1
            flags, stages = wave_details([rows[d] for d in window])
            for name, steps in stages.items():
                counts = funnels[name]
                counts["eligible"] += 1
                for step, passed in steps:
                    counts.setdefault(step, 0)
                    if not passed:
                        # Preserve zeroes for downstream stages in every report.
                        for later, _ in steps:
                            counts.setdefault(later, 0)
                        break
                    counts[step] += 1
            for policy,selected in flags.items():
                if not selected: continue
                for horizon in HORIZONS:
                    m=metrics[policy][str(horizon)]
                    m["selected"]+=1
                    if i+horizon>=len(calendar):
                        m["pending"]+=1;continue
                    span=calendar[i+1:i+horizon+1]
                    if actions_between(actions,code,day,span[-1]):
                        m["excluded_action"]+=1;continue
                    if any(d not in rows or d not in official or code not in official[d] for d in span):
                        m["missing"]+=1;continue
                    ret, adverse, favorable = path_outcome(rows, span)
                    m["returns"].append(ret)
                    m["days"].add(day)
                    outcomes_by_policy[policy][str(horizon)][day].append(ret)
                    adverse_by_policy[policy][str(horizon)].append(adverse)
                    favorable_by_policy[policy][str(horizon)].append(favorable)
                    for name, observation in compare_exit_paths(rows, window, span).items():
                        exit_observations[policy][str(horizon)][name].append(observation)
    for periods in metrics.values():
        for m in periods.values():
            r=m.pop("returns")
            days=m.pop("days")
            m.update(completed=len(r),distinct_signal_days=len(days),
                     average_net_pct=round(statistics.fmean(r),3) if r else None,
                     median_net_pct=round(statistics.median(r),3) if r else None,
                     positive_pct=round(100*sum(x>0 for x in r)/len(r),2) if r else None,
                     worst_net_pct=round(min(r),3) if r else None)
    for policy in POLICIES:
        for h in HORIZONS:
            key = str(h)
            m = metrics[policy][key]
            adverse = adverse_by_policy[policy][key]
            favorable = favorable_by_policy[policy][key]
            m["average_max_adverse_excursion_pct"] = round(statistics.fmean(adverse),3) if adverse else None
            m["worst_adverse_excursion_pct"] = round(min(adverse),3) if adverse else None
            m["average_max_favorable_excursion_pct"] = round(statistics.fmean(favorable),3) if favorable else None
            m["matched_rising_ma20_control"] = matched_daily_comparison(
                outcomes_by_policy[policy][key], outcomes_by_policy["rising_ma20_control"][key])
            m["exit_comparison"] = {name:summarize_exits(exit_observations[policy][key][name]) for name in EXIT_POLICIES}
    return {"schema":1,"kind":"retrospective_wave_diagnostic","rule_version":RULE_VERSION,
            "status":"OBSERVED_DIAGNOSTIC_ONLY" if examined else "INSUFFICIENT_65_BAR_HISTORY",
            "cutoff":cutoff,"official_window":[data_days[0],data_days[-1]],
            "cached_symbols":len(candles),"eligible_symbols":len(covered),"examined_symbol_sessions":examined,
            "warmup_rejected":warmup_rejected,"known_action_signal_excluded":action_rejected,
            "conflicting_symbols":rejected_conflicts,"round_trip_cost_pct":COST*100,"metrics":metrics,
            "eligibility_by_signal_day":dict(sorted(eligible_by_day.items())),
            "condition_funnels":{k:dict(v) for k,v in funnels.items()},
            "benchmark_scope":"same-day eligible rising-MA20 watchlist, not TAIEX or independent benchmark",
            "excursion_scope":"daily high/low relative to next-session open; not a realized stop or target",
            "exit_research_scope":"fixed close-confirmed risk exits, next open inside baseline horizon; no optimization, fills or OOS claim",
            "entry":"next session open (hypothetical, not executable fill)", "exit":"signal + N sessions close",
            "source_scope":"TWSE cached watchlist, selected after observation; not full-market or survivorship-free",
            "corporate_action_scope":"known archive flags only; not adjusted or complete",
            "independent_oos_verified":False,"live_trading_verified":False,"automatic_promotions":False,
            "portfolio_return_available":False}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--archive",type=Path,default=Path("remote/daily_prices.json"))
    p.add_argument("--candles",type=Path,default=Path("data/twse_ohlcv"))
    p.add_argument("--cutoff",required=True)
    p.add_argument("--out",type=Path)
    a=p.parse_args()
    rows, files, bad=read_candles(a.candles,a.cutoff)
    r=study(json.loads(a.archive.read_text(encoding="utf-8")),rows,a.cutoff)
    r.update(month_files=files,rejected_source_symbols=bad)
    s=json.dumps(r,ensure_ascii=False,indent=2)
    if a.out:
        a.out.write_text(s+"\n",encoding="utf-8")
    print(s)

if __name__=="__main__":
    main()
