import copy
import datetime as dt
import unittest
from pathlib import Path
from tools.jei_wave_diagnostics import study, wave_flags, validate_month, kd, COST, SOURCE, matched_daily_comparison, path_outcome, compare_exit_paths, EXIT_POLICIES

def fixture(n=80):
    days=[]
    d=dt.date(2026,8,1)
    while len(days)<n:
        if d.weekday()<5: days.append(d.isoformat())
        d+=dt.timedelta(days=1)
    rows={}
    for i,day in enumerate(days):
        p=100+i/2
        rows[day]={"date":day,"open":p-.5,"high":p+1,"low":p-1,"close":p,"volume":1000}
    archive={"schema":1,"kind":"official_daily_close","days":{d:{"2330":r["close"]} for d,r in rows.items()},"corporate_actions":{}}
    return days,rows,archive

class WaveDiagnosticTests(unittest.TestCase):
    def test_warmup_and_flat(self):
        _,r,_=fixture()
        rows=list(r.values())
        with self.assertRaisesRegex(ValueError,"65"): wave_flags(rows[:64])
        flat=[dict(x,open=100,high=100,low=100,close=100) for x in rows]
        self.assertFalse(any(wave_flags(flat).values()))
        self.assertEqual(kd(flat)[-1],(50,50))

    def test_next_open_and_pending(self):
        days,rows,a=fixture()
        result=study(a,{"2330":rows},days[-1])
        m=result["metrics"]["rising_ma20_control"]["3"]
        self.assertEqual(m["selected"],16)
        self.assertEqual(m["completed"],13)
        self.assertEqual(m["pending"],3)
        expected=[100*(rows[days[i+3]]["close"]/rows[days[i+1]]["open"]-1-COST) for i in range(64,77)]
        self.assertAlmostEqual(m["average_net_pct"],sum(expected)/len(expected),places=3)
        self.assertFalse(result["independent_oos_verified"])
        self.assertFalse(result["automatic_promotions"])

    def test_future_not_in_prefix(self):
        days,rows,a=fixture()
        cutoff=days[70]
        first=study(a,{"2330":rows},cutoff)
        changed=copy.deepcopy(rows)
        changed[days[-1]]["close"]=99999
        self.assertEqual(first,study(a,{"2330":changed},cutoff))

    def test_conflict_rejects_symbol(self):
        days,rows,a=fixture()
        a["days"][days[3]]["2330"]=999
        report=study(a,{"2330":rows},days[-1])
        self.assertEqual(report["conflicting_symbols"],["2330"])
        self.assertEqual(report["examined_symbol_sessions"],0)

    def test_gap_rejects_warmup(self):
        days,rows,a=fixture()
        rows.pop(days[30])
        report=study(a,{"2330":rows},days[-1])
        self.assertEqual(report["examined_symbol_sessions"],0)
        self.assertGreater(report["warmup_rejected"],0)

    def test_corporate_action_excluded_without_retroactive_signal_deletion(self):
        days,rows,a=fixture()
        a["corporate_actions"]={days[66]:{"2330":"除息"}}
        result=study(a,{"2330":rows},days[-1])
        m=result["metrics"]["rising_ma20_control"]["3"]
        self.assertEqual(m["selected"],2)
        self.assertEqual(m["excluded_action"],2)
        self.assertEqual(m["completed"],0)

    def test_source_gate(self):
        days,rows,_=fixture()
        day=days[0]
        p={"code":"2330","market":"TWSE","source":SOURCE,"adjusted_for_corporate_actions":False,
           "ohlcv_units":{"price":"TWD per share","volume":"shares"},"ohlcv":[rows[day]]}
        path=Path("2330-"+day[:7].replace("-","")+".json")
        self.assertEqual(validate_month(path,p,day)[1][day],rows[day])
        for change in ({"code":"2317"},{"adjusted_for_corporate_actions":True},{"ohlcv":[dict(rows[day],high=1)]},{"ohlcv":[rows[day],rows[day]]}):
            with self.assertRaises(ValueError): validate_month(path,{**p,**change},day)

    def test_funnel_and_same_day_control(self):
        days,rows,a=fixture()
        r=study(a,{"2330":rows},days[-1])
        self.assertEqual(sum(r["eligibility_by_signal_day"].values()),16)
        for funnel in r["condition_funnels"].values():
            counts=list(funnel.values())
            self.assertEqual(counts[0],16)
            self.assertTrue(all(a>=b for a,b in zip(counts,counts[1:])))
        control=r["metrics"]["rising_ma20_control"]["3"]["matched_rising_ma20_control"]
        self.assertEqual(control["matched_signal_days"],13)
        self.assertEqual(control["average_daily_excess_pct_points"],0)
        self.assertEqual(matched_daily_comparison({"a":[2,4],"b":[10]},{"a":[1,2],"c":[0]})["average_daily_excess_pct_points"],1.5)
        self.assertIsNone(matched_daily_comparison({},{"a":[0]})["average_daily_excess_pct_points"])

    def test_excursions_not_stop_fills(self):
        _,rows,_=fixture()
        span=list(rows)[65:68]
        r,adverse,favorable=path_outcome(rows,span)
        entry=rows[span[0]]["open"]
        self.assertAlmostEqual(r,100*(rows[span[-1]]["close"]/entry-1-COST))
        self.assertAlmostEqual(adverse,100*(min(rows[d]["low"] for d in span)/entry-1))
        self.assertAlmostEqual(favorable,100*(max(rows[d]["high"] for d in span)/entry-1))
        self.assertLess(adverse,0)

    def test_exit_gap_and_no_lookahead(self):
        days,rows,_=fixture()
        window,span=days[:65],days[65:68]
        rows[span[0]]=dict(rows[span[0]],open=100,high=101,low=90,close=94)
        rows[span[1]]=dict(rows[span[1]],open=88,high=93,low=87,close=92)
        rows[span[2]]=dict(rows[span[2]],open=100,high=106,low=99,close=105)
        outcome=compare_exit_paths(rows,window,span)
        for policy in EXIT_POLICIES:
            self.assertEqual(outcome[policy]["trigger_day"],span[0])
            self.assertEqual(outcome[policy]["exit_day"],span[1])
            self.assertAlmostEqual(outcome[policy]["net"],100*(88/100-1-COST))
            self.assertAlmostEqual(outcome[policy]["excess"],-17)
        self.assertEqual(compare_exit_paths(rows,window,span[:1])["close_loss_5pct_next_open"]["early_exit"],False)

    def test_exit_comparison_same_completed_cohort(self):
        days,rows,a=fixture()
        r=study(a,{"2330":rows},days[-1])
        for policy in r["metrics"].values():
            for m in policy.values():
                for summary in m["exit_comparison"].values():
                    self.assertEqual(summary["n"],m["completed"])
                    self.assertFalse(summary["executable_fill_verified"])
        m=r["metrics"]["rising_ma20_control"]["3"]
        self.assertEqual(m["exit_comparison"]["close_loss_5pct_next_open"]["average_excess_vs_fixed_hold_pct_points"],0)

if __name__=="__main__": unittest.main()
