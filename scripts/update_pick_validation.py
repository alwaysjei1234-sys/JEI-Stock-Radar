#!/usr/bin/env python3
"""JEI forward-only stock-pick validation, independent of broker fills and private holdings.

Each vetted daily close freezes that day's top picks. Day 3/7/15/20/30/40/60
means *future archived trading closes*, not calendar days. A missing horizon
is pending, not a loss, win or a guessed exit. No automatic parameter tuning.
"""
import argparse
import json
import math
import re
import statistics
from scripts.pick_risk_metrics import max_close_drawdown, duplicate_signal_summary
from scripts.public_holding_signals import is_safe_public_holdings
from scripts.corporate_actions import validated_actions, actions_between
from scripts.market_sessions import closure_reason, next_expected_session
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "remote/system.json"
DAILY = ROOT / "remote/daily_prices.json"
PICKS = ROOT / "remote/pick_history.json"
REPORT = ROOT / "remote/pick_validation.json"
TZ = ZoneInfo("Asia/Taipei")
GROUPS = ("attack", "next", "monster", "tomorrow_monster", "future_monster")
HORIZONS = (3, 7, 15, 20, 30, 40, 60)
FEE = 0.001425
SELL_TAX = 0.003
MAX_PICKS = 5


def quote(quotes, code):
    try:
        raw = quotes.get(code, 0)
        if isinstance(raw, bool):
            return None
        p = float(raw)
        return p if math.isfinite(p) and p > 0 else None
    except (ValueError, TypeError, AttributeError):
        return None


def close_verified(feed, archive, date):
    """Strict same-date official close. Never use a quote fetched on the next day."""
    if not isinstance(feed, dict) or not isinstance(archive, dict):
        return False
    market = feed.get("market") or {}
    if not isinstance(market, dict) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(date)):
        return False
    # Legacy snapshots may omit these fields, but explicit live/read-only or
    # no-new-pick gates cannot authorize either picks or a sealed empty session.
    # Require JSON false exactly: null, strings and numeric zero are not proof.
    if any(key in market and market[key] is not False
           for key in ("live_valid", "historical_readonly", "no_new_picks")):
        return False
    # Explicit provenance must agree with the signal date. Older snapshots
    # without these optional fields remain subject to all existing checks.
    if ("source_data_date" in feed and feed["source_data_date"] != date
            or "market_data_as_of" in market and market["market_data_as_of"] != date):
        return False
    count = market.get("close_count")
    if (feed.get("data_date") != date or market.get("mode") != "今日收盤"
            or market.get("stale") is not False or isinstance(count, bool)
            or not isinstance(count, (int, float)) or not math.isfinite(count)
            or count < 500 or not float(count).is_integer()):
        return False
    if not is_safe_public_holdings(feed.get("holdings")):
        return False
    try:
        stamp = datetime.strptime(feed["updated_at"], "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
        if (stamp.date().isoformat() != date or stamp.hour*60+stamp.minute < 810
                or closure_reason(stamp.date()) is not None):
            return False
    except (KeyError, ValueError, TypeError):
        return False
    if archive.get("schema") != 1 or archive.get("kind") != "official_daily_close":
        return False
    days = archive.get("days")
    prices = days.get(date) if isinstance(days, dict) else None
    return isinstance(prices, dict) and sum(quote(prices, x) is not None for x in prices) >= 500


def freeze_picks(feed, prices, date, origin="scheduled_close"):
    """Records exactly the historical top-five ordering; no hindsight or repricing."""
    frozen = []
    for group in GROUPS:
        seen = set()
        source = feed.get(group) or []
        if not isinstance(source, list):
            continue
        for original_rank, row in enumerate(source[:MAX_PICKS], 1):
            if not isinstance(row, dict):
                continue
            code = str(row.get("code") or "").strip()
            if not re.fullmatch(r"\d{4}", code) or code in seen:
                continue
            price = quote(prices, code)
            # JSON booleans must not become 0/1 strategy scores or prices.
            if any(isinstance(row.get(key), bool) for key in ("price", "score")):
                continue
            try:
                shown = float(row.get("price"))
                score = float(row.get("score"))
            except (TypeError, ValueError):
                continue
            # The recorded recommendation must agree with the official archive.
            if (price is None or not math.isfinite(shown) or not math.isfinite(score)
                    or shown <= 0 or abs(shown / price - 1) > 0.005):
                continue
            seen.add(code)
            frozen.append({
                "id": f"{date}:{group}:{code}", "day": date, "group": group,
                "rank": original_rank, "code": code,
                "name": str(row.get("name") or code)[:40],
                "score": round(score, 2),
                "signal_close": price, "origin": origin,
                "selection_policy": str(feed.get("selection_policy") or "legacy-unversioned")[:80]
            })
    return frozen


def net_percent(start, finish):
    # Estimated round-trip friction, NOT a claim of executable close fill.
    return 100 * (finish*(1-FEE-SELL_TAX) / (start*(1+FEE)) - 1)


def archive_session_day(key):
    """Accept canonical real dates before consulting the closure calendar."""
    if not isinstance(key, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", key):
        return False
    try:
        day = date.fromisoformat(key)
    except ValueError:
        return False
    return closure_reason(day) is None


def compile_report(frozen, archive, updated_at, empty_session_days=()):
    days_data = archive["days"]
    corporate_actions=validated_actions(archive)
    official_days = sorted(k for k,v in days_data.items()
                  if archive_session_day(k)
                  and isinstance(v,dict)
                  and sum(quote(v,c) is not None for c in v)>=500)
    # A whole missing/low-coverage session cannot shorten a fixed horizon.
    # The calendar supplies missing slots, never invented prices. Existing
    # verified observations remain the authority for actual archived prices,
    # but coverage alone cannot turn a confirmed closure into a trading day.
    days_data={day:days_data[day] for day in official_days}
    session_days=set(official_days)
    for left,right in zip(official_days,official_days[1:]):
        expected=next_expected_session(left)
        while expected is not None and expected<right:
            session_days.add(expected)
            expected=next_expected_session(expected)
    days=sorted(session_days)
    observed = []
    for p in frozen:
        if p["day"] not in days_data:
            continue
        first = quote(days_data[p["day"]], p["code"])
        if first is None or abs(first/p["signal_close"]-1) > 0.005:
            continue
        origin_idx = days.index(p["day"])
        progression = []
        # Keep the completed horizons separate; do not include signals without exits.
        for horizon in HORIZONS:
            final_idx = origin_idx+horizon
            if final_idx >= len(days):
                progression.append({"trading_days":horizon, "status":"pending"})
                continue
            last_day = days[final_idx]
            last_price = quote(days_data.get(last_day,{}),p["code"])
            if last_price is None:
                progression.append({"trading_days":horizon, "status":"missing_price",
                                    "end_day":last_day})
                continue
            closes = [quote(days_data.get(d,{}),p["code"]) for d in days[origin_idx+1:final_idx+1]]
            close_returns = [(c/first-1)*100 for c in closes if c is not None]
            if len(close_returns) != horizon:
                progression.append({"trading_days":horizon, "status":"missing_price",
                                    "end_day":last_day,
                                    "observed_closes":len(close_returns),
                                    "expected_closes":horizon})
                continue
            events=actions_between(corporate_actions,p['code'],p['day'],last_day)
            if events:
                progression.append({'trading_days':horizon,'status':'corporate_action_unadjusted',
                    'end_day':last_day,'events':events,'observed_closes':len(close_returns),
                    'expected_closes':horizon})
                continue
            progression.append({
                "trading_days":horizon, "status":"complete", "end_day":last_day,
                "end_close":last_price, "gross_return_pct":round((last_price/first-1)*100,3),
                "estimated_net_return_pct":round(net_percent(first,last_price),3),
                "best_close_return_pct":round(max(close_returns),3) if close_returns else None,
                "worst_close_return_pct":round(min(close_returns),3) if close_returns else None,
                "max_close_drawdown_pct":max_close_drawdown(first, closes),
                "observed_closes":sum(c is not None for c in closes),
                "expected_closes":horizon
            })
        latest = None
        for d in reversed(days[origin_idx+1:]):
            end = quote(days_data.get(d,{}),p["code"])
            if end is not None:
                latest={"day":d,"price":end,"gross_return_pct":round((end/first-1)*100,3)}
                events=actions_between(corporate_actions,p['code'],p['day'],d)
                if events:latest.update(gross_return_pct=None,corporate_action_unadjusted=True,events=events)
                break
        observed.append({**p, "outcomes":progression, "latest_observation":latest})
    # Outcome-price freshness does not prove that signals were sealed each day.
    # Explicit verified no-candidate sessions count as sealed, never as picks.
    pick_days={p["day"] for p in observed}
    sealed_days=pick_days | {d for d in empty_session_days if d in days_data}
    first_sealed=min(sealed_days) if sealed_days else None
    expected=[d for d in days if first_sealed is not None and d>=first_sealed]
    missing=[d for d in expected if d not in sealed_days]
    coverage={"status":("incomplete" if missing else "complete") if sealed_days else "unavailable",
              "latest_frozen_pick_day":max(pick_days) if pick_days else None,
              "latest_sealed_session_day":max(sealed_days) if sealed_days else None,
              "expected_sessions":len(expected),
              "sealed_sessions":sum(d in sealed_days for d in expected),
              "missing_sessions":missing}
    groups = {}
    for group in GROUPS:
        groups[group] = {}
        for horizon in HORIZONS:
            results = [r for p in observed if p["group"] == group
                       for r in p["outcomes"]
                       if r["trading_days"]==horizon and r["status"]=="complete"]
            values = [r["estimated_net_return_pct"] for r in results]
            m = len(values)
            groups[group][str(horizon)] = {
                "completed":m,
                "pending":sum(1 for p in observed if p["group"]==group
                              for r in p["outcomes"] if r["trading_days"]==horizon
                              and r["status"]=="pending"),
                "missing_price":sum(1 for p in observed if p["group"]==group
                                    for r in p["outcomes"] if r["trading_days"]==horizon
                                    and r["status"]=="missing_price"),
                'corporate_action_unadjusted':sum(1 for p in observed if p['group']==group
                    for r in p['outcomes'] if r['trading_days']==horizon and r['status']=='corporate_action_unadjusted'),
                "win_rate_pct":round(100*sum(v>0 for v in values)/m,2) if m else None,
                "avg_estimated_net_pct":round(statistics.mean(values),3) if m else None,
                "median_estimated_net_pct":round(statistics.median(values),3) if m else None,
                "best_estimated_net_pct":round(max(values),3) if m else None,
                "worst_estimated_net_pct":round(min(values),3) if m else None,
                "worst_max_close_drawdown_pct":round(min(r["max_close_drawdown_pct"] for r in results),3) if m else None,
            }
    return {
        "schema":1, "mode":"forward_official_close_pick_validation",
        "updated_at":updated_at, "latest_official_day":official_days[-1] if official_days else None,
        "horizons_trading_days":list(HORIZONS), "groups":groups, "picks":observed,
        "duplicate_signal_summary":duplicate_signal_summary(observed),
        "total_frozen_picks":len(frozen), "signal_coverage":coverage,
        "analysis_notes":[
            "每個交易日的主攻／下一棒／妖股／明日妖股／未來妖股取當時前五檔，當日官方收盤價封存；不得事後換股或補選贏家。",
            "3、7、15、20、30、40、60 為後續交易日數（20日約1個月、40日約2個月、60日約3個月），未到期一律 pending。",
            "假設訊號日收盤買入、指定未來收盤賣出，只是股價觀察；無法保證當時能成交。估算買賣兩端手續費及賣出交易稅；不含滑價、最低手續費。",
            "不同分類可能包含相同股票，不能把類別績效當成獨立投資組合；未成熟或缺價樣本不能算勝負。",
            '跨越已知除權息且尚未核算權利/現金調整的樣本保留原訊號及收盤價，但不計勝負、報酬或回撤；未完整涵蓋所有公司行動。',
            "僅以事前保存名單與日後已驗證官方收盤計分。有效樣本不足時不選最佳策略、不自動修改參數。"
        ],
        "estimated_costs":{"buy_fee":FEE,"sell_fee":FEE,"sell_tax":SELL_TAX,
                           "slippage_included":False}
    }


def update(feed, archive, prior, now):
    """Return updated immutable historical picks and report without network activity."""
    if not isinstance(prior,dict) or prior.get("schema")!=1 or not isinstance(prior.get("picks"),list):
        raise ValueError("選股封存帳本格式錯誤，不可覆寫")
    days=archive.get("days") if isinstance(archive,dict) else None
    if not isinstance(days,dict) or archive.get("kind")!="official_daily_close":
        raise ValueError("官方每日收盤封存不可用")
    local=now.astimezone(TZ)
    today=local.date().isoformat()
    # A dated archive is not proof that a future session has already closed.
    # Use a local view for this calculation; never rewrite source prices or
    # let an as-of replay consume later outcomes (including today's pre-close).
    closed_today=local.hour*60+local.minute>=810
    days={day:prices for day,prices in days.items()
          if isinstance(day,str) and (day<today or day==today and closed_today)}
    archive={**archive,"days":days}
    asof=str(feed.get("data_date") or "")
    stored=list(prior["picks"])
    # Historical signals are append-only: reject corrupt or duplicated identities.
    ids=set()
    for pick in stored:
        if not isinstance(pick,dict):
            raise ValueError("封存推薦資料格式錯誤，不可覆寫")
        identity=pick.get("id")
        expected=f"{pick.get('day')}:{pick.get('group')}:{pick.get('code')}"
        if not isinstance(identity,str) or identity!=expected or identity in ids:
            raise ValueError("封存推薦識別碼錯誤或重複，不可覆寫")
        ids.add(identity)
    empty_sessions=prior.get("empty_sessions",[])
    if not isinstance(empty_sessions,list):
        raise ValueError("空名單交易日封存格式錯誤")
    empty_sessions=[dict(x) if isinstance(x,dict) else x for x in empty_sessions]
    sealed_days={p["day"] for p in stored}
    for session in empty_sessions:
        if not isinstance(session,dict):
            raise ValueError("空名單交易日封存格式錯誤")
        day=session.get("day")
        try:
            stamp=datetime.strptime(session.get("feed_updated_at",""),"%Y-%m-%d %H:%M").replace(tzinfo=TZ)
        except (ValueError,TypeError):
            raise ValueError("空名單交易日缺少有效收盤時間") from None
        prices=days.get(day) if isinstance(day,str) else None
        if (not isinstance(day,str) or session.get("status")!="verified_no_candidates" or day in sealed_days
                or stamp.date().isoformat()!=day or stamp.hour*60+stamp.minute<810
                or stamp>local or not isinstance(prices,dict)
                or sum(quote(prices,c) is not None for c in prices)<500
                or not isinstance(session.get("selection_policy"),str)
                or not 1<=len(session["selection_policy"])<=80):
            raise ValueError("空名單交易日封存無法核對，不可覆寫")
        sealed_days.add(day)
    captured=False
    origin="scheduled_close"
    # The very first import may seed the latest *audited* Friday close on a
    # weekend; never manufacture prior multi-day historical picks.
    bootstrap=(not sealed_days and asof in days and asof==max(days)
               and 0 <= (local.date()-datetime.strptime(asof,"%Y-%m-%d").date()).days <= 7
               if re.fullmatch(r"\d{4}-\d{2}-\d{2}",asof) else False)
    # Require every expected exchange session to have an immutable observation.
    # Checking only dates that are present in the archive misses an entire
    # absent official-close file and silently biases the selected cohorts.
    # Confirm unexpected exchange closures in market_sessions before resuming.
    if (sealed_days and asof==today and asof in days
            and close_verified(feed, archive, asof) and asof > max(sealed_days)):
        expected = next_expected_session(max(sealed_days))
        if expected != asof:
            raise ValueError(
                "封存日之間存在尚未記錄或缺少官方收盤行情的交易日，"
                "須補回當日來源或核實休市日期，停止新增以避免績效樣本偏差")
    if asof==today or bootstrap:
        stamp = None
        try:
            stamp = datetime.strptime(str(feed.get("updated_at") or ""),
                                      "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
        except (ValueError, TypeError):
            pass
        # Prevent a future-dated feed from being captured before the session.
        if (stamp is not None and stamp <= local and
                close_verified(feed,archive,asof)):
            if asof not in sealed_days:
                origin="verified_archive_bootstrap" if bootstrap and asof!=today else origin
                new=freeze_picks(feed,days[asof],asof,origin)
                if not new:
                    # Only explicit empty arrays prove a legitimate no-signal day.
                    # Missing groups or rejected nonempty candidates remain errors.
                    if not all(isinstance(feed.get(g),list) and not feed[g] for g in GROUPS):
                        raise ValueError("已驗證行情但沒有可封存的選股名單")
                    empty_sessions.append({
                        "day":asof,"status":"verified_no_candidates",
                        "feed_updated_at":feed["updated_at"],"origin":origin,
                        "selection_policy":str(feed.get("selection_policy") or "legacy-unversioned")[:80]
                    })
                stored.extend(new)
                captured=True
    # Even without a fresh feed, all previously sealed picks get their horizons
    # recomputed from verified official close archives.
    report=compile_report(stored,archive,local.strftime("%Y-%m-%d %H:%M"),
                          empty_session_days=[s["day"] for s in empty_sessions])
    if len(report["picks"])!=len(stored):
        raise ValueError("封存推薦無法完整核對官方歷史收盤價，拒絕產生不完整績效")
    report_ids={p["id"] for p in report["picks"]}
    if report_ids!={p["id"] for p in stored}:
        raise ValueError("績效報表與封存帳本的推薦識別碼不一致")
    ledger={"schema":1,"mode":"immutable_asof_pick_archive","picks":stored}
    if empty_sessions:
        ledger["empty_sessions"]=empty_sessions
        report["empty_sessions"]=[dict(x) for x in empty_sessions]
    return ledger,report,captured


def main(report_only=False):
    now=datetime.now(TZ)
    feed={} if report_only else json.loads(FEED.read_text(encoding="utf-8"))
    archive=json.loads(DAILY.read_text(encoding="utf-8"))
    prior=json.loads(PICKS.read_text(encoding="utf-8")) if report_only or PICKS.exists() else {
        "schema":1,"mode":"immutable_asof_pick_archive","picks":[]}
    ledger,report,captured=update(feed,archive,prior,now)
    if captured or not PICKS.exists():
        # Atomic replacement avoids leaving a truncated archive after interruption.
        temp=PICKS.with_suffix(".json.tmp")
        temp.write_text(json.dumps(ledger,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        temp.replace(PICKS)
    # Refresh when the schema or risk fields change, even on a non-trading day.
    if (captured or not REPORT.exists() or
            any(json.loads(REPORT.read_text(encoding="utf-8")).get(key) != report.get(key)
                for key in ("schema", "mode", "latest_official_day", "horizons_trading_days", "duplicate_signal_summary", "groups", "picks", "total_frozen_picks", "analysis_notes", "estimated_costs", "empty_sessions", "signal_coverage")) or
            (bool(report["picks"]) and "max_close_drawdown_pct" not in REPORT.read_text(encoding="utf-8"))):
        temp=REPORT.with_suffix(".json.tmp")
        temp.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        temp.replace(REPORT)
    print(json.dumps({"captured":captured,"latest_official_day":report["latest_official_day"],
                      "picks":len(ledger["picks"]),
                      "completed_3day":sum(1 for p in report["picks"]
                              for x in p["outcomes"] if x["trading_days"]==3 and x["status"]=="complete")},
                     ensure_ascii=False))


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--report-only", action="store_true",
                        help="Update outcomes using the existing frozen picks")
    main(report_only=parser.parse_args().report_only)
