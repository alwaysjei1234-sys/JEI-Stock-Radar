"""Official close transport failures must survive read-only snapshot retention."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from datetime import datetime
from unittest.mock import patch
from scripts import update_system as u
import test_intraday_outage_retention as retained_fixtures

class OfficialCloseDiagnosticsTests(unittest.TestCase):
    def test_failure_keeps_exchange_date_and_safe_code_without_exception_text(self):
        now=datetime(2026,11,6,15,0,tzinfo=u.TZ)
        for market in ('TWSE','TPEX'):
            with self.subTest(market=market):
                diagnostic={}
                twse=[] if market=='TPEX' else None
                with patch.object(u,'fetch_twse_daily',side_effect=TimeoutError('PRIVATE_TOKEN') if market=='TWSE' else None,return_value=twse),patch.object(u,'fetch_tpex_daily',side_effect=TimeoutError('PRIVATE_TOKEN')),contextlib.redirect_stdout(io.StringIO()):
                    rows,day=u.fetch_latest_offhours_close([],now,'2026-11-06',diagnostic)
                self.assertEqual((rows,day),([],None))
                self.assertEqual(diagnostic['failures'],[{'market':market,'day':'2026-11-06','code':'request_timeout'}])
                self.assertNotIn('PRIVATE',str(diagnostic))

    def test_wrapped_timeout_and_unknown_errors_use_only_fixed_public_codes(self):
        wrapped=RuntimeError('PRIVATE_RESPONSE_BODY')
        wrapped.__cause__=TimeoutError('PRIVATE_URL')
        for error,code in ((wrapped,'request_timeout'),
                           (RuntimeError('PRIVATE_TOKEN'),'source_unavailable_or_unverified')):
            diagnostic={}
            with patch.object(u,'fetch_twse_daily',side_effect=error),contextlib.redirect_stdout(io.StringIO()):
                u.fetch_latest_offhours_close([],datetime(2026,11,6,15,tzinfo=u.TZ),'2026-11-06',diagnostic)
            self.assertEqual(diagnostic['failures'][0]['code'],code)
            self.assertNotIn('PRIVATE',str(diagnostic))

    def test_actual_main_persists_failure_while_preserving_prices_and_risk_gate(self):
        class Clock(datetime):
            @classmethod
            def now(cls,tz=None):return cls(2026,11,6,15,0,tzinfo=u.TZ)
        prior=retained_fixtures.IntradayOutageRetentionTests().snapshot()
        rows=[{'code':str(1000+i),'name':'fixture','market':'TWSE' if i<500 else 'TPEX',
               'date':'1151106' if i<500 else '1151105','close':99,'change':-1,'pct':-1,
               'open':100,'high':100,'low':99,'value':100000000,'volume':1000000} for i in range(1000)]
        with tempfile.TemporaryDirectory() as temp:
            out,hist,daily=[Path(temp)/name for name in ('system.json','history.json','daily.json')]
            out.write_text(json.dumps(prior));hist.write_text('[]');daily.write_text('{"schema":1,"days":{}}')
            before=(hist.read_bytes(),daily.read_bytes())
            with patch.object(u,'OUT',out),patch.object(u,'HISTORY',hist),patch.object(u,'DAILY_PRICES',daily),patch.object(u,'datetime',Clock),patch.object(u,'fetch_initial_market_sources',return_value=(rows,[],[])),patch.object(u,'norm_twse',side_effect=lambda x:x),patch.object(u,'fetch_twse_daily',return_value=rows[:500]),patch.object(u,'fetch_tpex_daily',side_effect=TimeoutError('PRIVATE_TOKEN')),patch.object(u,'fetch_json',side_effect=RuntimeError('PRIVATE_TOKEN')),patch.object(u,'fetch_institutional',return_value=({},[],{})),patch.object(u,'enrich_live',side_effect=lambda rows,**kwargs:(rows,0,None,[],{})),contextlib.redirect_stdout(io.StringIO()):
                u.main()
            published=json.loads(out.read_text())
            self.assertEqual(published['market']['live_diagnostics']['official_close_refresh']['failures'],[{'market':'TPEX','day':'2026-11-06','code':'request_timeout'}])
            self.assertEqual(published['updated_at'],prior['updated_at'])
            self.assertFalse(published['risk']['actionable'])
            self.assertTrue(published['market']['no_new_picks'])
            self.assertNotIn('PRIVATE_TOKEN',out.read_text())
            self.assertEqual((hist.read_bytes(),daily.read_bytes()),before)
