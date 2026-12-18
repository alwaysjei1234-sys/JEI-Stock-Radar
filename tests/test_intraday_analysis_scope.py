"""An intraday coverage threshold never makes unrefreshed closes current."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from datetime import datetime
from unittest.mock import patch
from scripts import update_system as u

class IntradayAnalysisScopeTests(unittest.TestCase):
    def build_snapshot(self, start, completed, live_count=600, verify_close_calls=False, only_market=None):
        class Clock(datetime):
            current = start
            @classmethod
            def now(cls,tz=None):return cls.current
        rows=[]
        for i in range(1000):
            pct=1 if i<300 else -1 if i<600 else 9
            rows.append({'code':str(1000+i),'name':'fixture','market':only_market or ('TWSE' if i<500 else 'TPEX'),'date':'1151104',
                         'close':100+pct,'change':pct,'pct':pct,'open':100,'high':100+pct if pct>0 else 100,
                         'low':99,'value':100000000,'volume':1000000})
        def live(actual,**kwargs):
            Clock.current = completed
            for r in actual[:live_count]:r.update(live=True,quote_time=completed.strftime('%Y-%m-%d %H:%M:%S'))
            return actual,live_count,-1,[],{}
        with tempfile.TemporaryDirectory() as temp:
            out=Path(temp)/'system.json';hist=Path(temp)/'history.json';daily=Path(temp)/'daily.json'
            out.write_text('{"holdings":{},"risk":{},"data_date":"2026-11-04"}');hist.write_text('[]');daily.write_text('{"schema":1,"days":{}}')
            with patch.object(u,'OUT',out),patch.object(u,'HISTORY',hist),patch.object(u,'DAILY_PRICES',daily),patch.object(u,'datetime',Clock),patch.object(u,'fetch_initial_market_sources',return_value=(rows,[],[])),patch.object(u,'norm_twse',side_effect=lambda x:x),patch.object(u,'fetch_latest_offhours_close',side_effect=lambda rows,*args:(rows,None)),patch.object(u,'fetch_json',side_effect=RuntimeError('no current official data')) as official_fetch,patch.object(u,'fetch_twse_daily',side_effect=RuntimeError('no current close')) as daily_fetch,patch.object(u,'fetch_institutional',return_value=({},['no current institutions'],{})) as institutional_call,patch.object(u,'enrich_live',side_effect=live),patch.object(u,'backfill_twse_history',side_effect=lambda history,*args:(history,[])),patch.object(u,'build_sector_stats',wraps=u.build_sector_stats) as sectors,contextlib.redirect_stdout(io.StringIO()):
                u.main()
                if completed.hour*60+completed.minute < 810:
                    institutional_call.assert_not_called()  # no same-day T86 before close
                else:
                    institutional_call.assert_called_once_with('2026-11-05')
                if verify_close_calls:
                    close_due = start.hour*60+start.minute >= 810
                    self.assertEqual(daily_fetch.call_count, int(close_due))
                    tpex_retry=[c for c in official_fetch.call_args_list
                                if str(c.args[0]).startswith(u.TPEX_STOCK+'?')]
                    self.assertEqual(len(tpex_retry), int(close_due))
                    index_retry=[c for c in official_fetch.call_args_list
                                 if str(c.args[0]).startswith(u.TWSE_DAILY+'?')]
                    self.assertEqual(len(index_retry), int(completed.hour*60+completed.minute >= 810))
                snap=json.loads(out.read_text())
            return snap, len(sectors.call_args.args[0])

    def test_missing_exchange_cannot_pass_with_a_shrunken_denominator(self):
        clock=datetime(2026,11,5,10,0,tzinfo=u.TZ)
        for market, missing in (('TWSE','TPEX'),('TPEX','TWSE')):
            with self.subTest(market=market):
                snap,_=self.build_snapshot(clock,clock,only_market=market)
                self.assertFalse(snap['market']['live_valid'])
                self.assertTrue(snap['market']['no_new_picks'])
                self.assertFalse(snap['risk']['actionable'])
                self.assertEqual(snap['market']['live_count'],600)
                self.assertIn('missing_official_market:'+missing,
                              snap['market']['live_diagnostics']['errors'])

    def test_daily_close_retries_wait_until_release_without_delaying_live_scan(self):
        # Replay the 12/14 morning recovery's unavailable MI_INDEX close calls.
        # Same calendar day is not evidence that a closing report exists yet.
        for hour, minute in ((8,50),(10,7),(13,29),(13,30)):
            clock=datetime(2026,11,5,hour,minute,tzinfo=u.TZ)
            with self.subTest(clock=clock):
                snap,_=self.build_snapshot(clock,clock,verify_close_calls=True)
                if hour==10:
                    self.assertTrue(snap['market']['live_valid'])
                    self.assertEqual(snap['market']['index']['source'],'TWSE MIS validated quote')
                    self.assertEqual(snap['market']['live_count'],600)
        self.build_snapshot(datetime(2026,11,5,13,29,tzinfo=u.TZ),
                            datetime(2026,11,5,13,31,tzinfo=u.TZ),verify_close_calls=True)

    def test_main_uses_only_live_stocks_for_breadth_sectors_and_candidates(self):
        clock=datetime(2026,11,5,10,0,tzinfo=u.TZ)
        snap, sector_count=self.build_snapshot(clock, clock)
        self.assertEqual(sector_count,600)
        self.assertEqual(snap['risk']['breadth'],50)
        self.assertEqual(snap['market']['live_coverage_pct'],60)
        self.assertEqual(snap['market']['close_count'],1000)
        for group in ['attack','next','monster','tomorrow_monster','future_monster']:
            self.assertTrue(all(int(r['code'])<1600 for r in snap[group]))
        self.assertIn('已驗證盤中樣本',snap['market']['brief'])

    def test_main_stamps_completed_scan_not_its_start(self):
        start=datetime(2026,11,5,10,0,tzinfo=u.TZ)
        done=datetime(2026,11,5,10,12,tzinfo=u.TZ)
        for count in (300,600):
            with self.subTest(live_count=count):
                snap,_=self.build_snapshot(start,done,count)
                self.assertEqual(snap['updated_at'],'2026-11-05 10:12')
                self.assertEqual(snap['market']['last_checked_at'],'2026-11-05 10:12')
                if count==300:
                    self.assertEqual(snap['market']['partial_live']['asof'],'2026-11-05 10:12')

    def test_scan_crossing_market_close_cannot_publish_live(self):
        start=datetime(2026,11,5,13,25,tzinfo=u.TZ)
        done=datetime(2026,11,5,13,35,tzinfo=u.TZ)
        snap,_=self.build_snapshot(start,done)
        self.assertIsNot(snap['market']['live_valid'], True)
        self.assertNotEqual(snap['market']['mode'],'盤中即時')

if __name__=='__main__':unittest.main()
