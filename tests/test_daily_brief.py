import unittest
import http.client
import copy
from unittest import mock
import json
import tempfile
import urllib.parse
import unittest.mock
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from scripts import build_daily_brief as b
from scripts import send_line_brief as line

CLOSE=datetime(2026,10,16,18,10,tzinfo=ZoneInfo("Asia/Taipei"))
FEED={"data_date":"2026-10-16",
      "market":{"mode":"今日收盤","stale":False,"close_count":1700,"status":"震盪"},
      "risk":{"score":26,"label":"正常","cash":"20%~30%","reasons":["加權 +0.30%"]},
      "sectors":[{"name":"記憶體","score":79,"avg_pct":2.74,"leaders":[{"name":"華邦電"}]}],
      "attack":[{"code":"2344","name":"華邦電","score":90,"price":58,"change_pct":3.0}],
      "holdings":{"PERSONAL":{"name":"NEVER_PUBLIC","cost":9999}}}
PAPER={"last_processed_day":"2026-10-16","capital_per_strategy":1000000,
       "strategies":{"fixed5":{"name":"固定 +5%","summary":{"estimated_liquidation_equity_ntd":970000}}}}

class BriefTests(unittest.TestCase):
    def test_explicit_market_source_day_must_match_brief_baseline(self):
        for edition in ('morning','close'):
            for value in ('2026-10-15','2026-10-19',None,True,20261016,[],{},
                          '2026-10-16T13:30:00+08:00','PRIVATE_SOURCE_VALUE'):
                with self.subTest(edition=edition,value=value):
                    feed=copy.deepcopy(FEED)
                    feed['market']['market_data_as_of']=value
                    valid,note=b.quality(feed,edition,CLOSE)
                    self.assertFalse(valid)
                    self.assertEqual(note,'市場來源日期與收盤基準日不符')
                    self.assertNotIn('PRIVATE_SOURCE_VALUE',note)
            for explicit in (False,True):
                feed=copy.deepcopy(FEED)
                if explicit:feed['market']['market_data_as_of']=feed['data_date']
                self.assertTrue(b.quality(feed,edition,CLOSE)[0])

    def test_verified_same_day_close_survives_later_failed_recheck(self):
        report={"date":"2026-10-16","edition":"close","status":"ready",
                "title":"VERIFIED_SAME_DAY_CLOSE"}
        document={"close":report,"checks":{"close":{
            "date":"2026-10-16","status":"pending","note":"later retry timed out"}}}
        selected,edition=line.select_dispatch(document,"close",CLOSE)
        self.assertEqual(edition,"close")
        self.assertIs(selected,report)
        self.assertEqual(selected["title"],"VERIFIED_SAME_DAY_CLOSE")

    def test_failed_recheck_identifies_retained_same_day_publication(self):
        feed=copy.deepcopy(FEED)
        feed["market"]["market_data_as_of"]="2026-10-15"
        verified=b.generate("close",CLOSE,FEED,PAPER)
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            paths={name:root/name for name in ("feed","paper","archive","brief")}
            paths["feed"].write_text(json.dumps(feed))
            paths["paper"].write_text(json.dumps(PAPER))
            paths["archive"].write_text(json.dumps({}))
            paths["brief"].write_text(json.dumps({"close":verified}))
            checked=b.build("close",CLOSE,paths["feed"],paths["paper"],
                            paths["brief"],paths["archive"])
            published=json.loads(paths["brief"].read_text())
        self.assertEqual(checked["status"],"pending")
        self.assertEqual(published["close"],verified)
        check=published["checks"]["close"]
        self.assertEqual(check["status"],"pending")
        self.assertEqual(check["published_report_status"],"ready")
        self.assertEqual(check["published_report_date"],"2026-10-16")
        self.assertIn("已保留同日較早完成驗證的報告",check["note"])
        self.assertNotEqual(check["note"],checked["note"])

    def test_build_and_line_notice_do_not_promote_conflicting_source_picks(self):
        feed=copy.deepcopy(FEED)
        feed['market']['market_data_as_of']='2026-10-15'
        feed['attack'][0]['name']='UNVERIFIED_PICK'
        feed['risk']['reasons']=['UNVERIFIED_RISK']
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);feed_path=root/'feed.json';paper_path=root/'paper.json'
            output=root/'brief.json';archive=root/'archive.json'
            feed_path.write_text(json.dumps(feed));paper_path.write_text(json.dumps(PAPER))
            report=b.build('close',CLOSE,feed_path,paper_path,output,archive)
            self.assertEqual(report['status'],'pending')
            published=json.loads(output.read_text())
            dispatch,edition=line.select_dispatch(published,'close',CLOSE)
            self.assertEqual(edition,'close_unavailable')
            body=str(line.payload(dispatch,'U'+'a'*32))
            self.assertNotIn('UNVERIFIED_',body)
            self.assertNotIn('NEVER_PUBLIC',body)
            self.assertIn('未通過驗證',body)

    def test_conflicting_retained_source_uses_price_archive_without_old_signals(self):
        now,feed,archive=self.retained_case()
        # Prior-session date is valid when it agrees with the actual baseline.
        feed['market']['market_data_as_of']=feed['data_date']
        self.assertTrue(b.quality(feed,'morning',now,archive)[0])
        feed['market']['market_data_as_of']='2026-10-29'
        feed['risk']['reasons']=['UNVERIFIED_RISK']
        feed['attack'][0]['name']='UNVERIFIED_PICK'
        report=b.generate('morning',now,feed,PAPER,us_fn=lambda n:[],
                          global_fn=lambda n:[],news_fn=lambda n:[],archive=archive)
        self.assertEqual(report['status'],'ready')
        self.assertEqual(report['source_date'],'2026-10-30')
        self.assertIn('評分與選股暫停',report['note'])
        self.assertNotIn('UNVERIFIED_',str(report))

    def test_stream_failures_do_not_abort_or_fabricate_morning_brief(self):
        # Exercise the actual urllib response.read boundary and build/persist path.
        class BrokenResponse:
            closed = False
            def __init__(self, error): self.error = error
            def __enter__(self): return self
            def __exit__(self, *args): self.closed = True
            def read(self, size=-1): raise self.error

        for error in (http.client.IncompleteRead(b"DO_NOT_PUBLISH_PARTIAL_BODY", 20),
                      http.client.BadStatusLine("DO_NOT_PUBLISH_PARTIAL_BODY"),
                      http.client.RemoteDisconnected("DO_NOT_PUBLISH_PARTIAL_BODY")):
            with self.subTest(error=type(error).__name__), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                paths = [root / name for name in ('feed.json', 'paper.json', 'brief.json', 'archive.json')]
                feed_path, paper_path, output_path, archive_path = paths
                feed_path.write_text(json.dumps(FEED))
                paper_path.write_text(json.dumps(PAPER))
                responses = []
                def open_response(*args, **kwargs):
                    response = BrokenResponse(error)
                    responses.append(response)
                    return response
                with mock.patch.object(b.urllib.request, 'urlopen', side_effect=open_response) as network:
                    report = b.build('morning', CLOSE, feed_path, paper_path, output_path, archive_path)
                self.assertEqual(network.call_count, len(b.US_SYMBOLS) + len(b.GLOBAL_SYMBOLS) + 2)
                self.assertTrue(all(response.closed for response in responses))
                self.assertEqual(report['status'], 'ready')
                self.assertEqual(report['source_date'], FEED['data_date'])
                self.assertEqual((report['us_market'], report['global_market'], report['news']), ([], [], []))
                self.assertIn('暫無可信來源', str(report['blocks']))
                self.assertEqual(json.loads(output_path.read_text())['morning'], report)
                self.assertNotIn('DO_NOT_PUBLISH_PARTIAL_BODY', output_path.read_text())
                self.assertNotIn('NEVER_PUBLIC', output_path.read_text())

    def test_quote_stream_failure_keeps_later_verified_parse_without_inventing_first(self):
        raw = {'chart': {'result': [{'meta': {'exchangeTimezoneName': 'Asia/Taipei'},
               'timestamp': [CLOSE.timestamp()-86400, CLOSE.timestamp()],
               'indicators': {'quote': [{'close': [100, 102]}]}}]}}
        with mock.patch.object(b, 'get_url', side_effect=[http.client.IncompleteRead(b'partial', 10), json.dumps(raw)]):
            quotes = b.fetch_market_symbols((('BAD', '缺失'), ('GOOD', '可用')), CLOSE)
        self.assertEqual([quote['name'] for quote in quotes], ['可用'])
        self.assertFalse(quotes[0]['closing_price_verified'])

    def test_news_stream_failure_keeps_later_query(self):
        rss = '<rss><channel><item><title>公開標題</title><link>https://example.com/public</link><pubDate>Fri, 16 Oct 2026 10:00:00 GMT</pubDate></item></channel></rss>'
        with mock.patch.object(b, 'get_url', side_effect=[http.client.BadStatusLine('partial'), rss]):
            headlines = b.fetch_news(CLOSE)
        self.assertEqual([item['title'] for item in headlines], ['公開標題'])

    def test_current_daily_bar_is_not_promoted_to_verified_close(self):
        now=datetime(2026,11,3,3,0,tzinfo=ZoneInfo('Asia/Taipei'))
        stamps=[datetime(2026,10,30,14,tzinfo=ZoneInfo('America/New_York')).timestamp(),
                datetime(2026,11,2,14,tzinfo=ZoneInfo('America/New_York')).timestamp()]
        raw={'chart':{'result':[{'meta':{'exchangeTimezoneName':'America/New_York'},
            'timestamp':stamps,'indicators':{'quote':[{'close':[100,102]}]}}]}}
        with mock.patch.object(b,'get_url',return_value=json.dumps(raw)):
            quotes=b.fetch_market_symbols((('^GSPC','S&P 500'),),now)
        self.assertEqual(len(quotes),1)
        quote=quotes[0]
        self.assertEqual((quote['date'],quote['close'],quote['change_pct']),('2026-11-02',102,2))
        self.assertFalse(quote['closing_price_verified'])
        self.assertEqual(quote['quote_kind'],'daily_bar_reference')
        self.assertEqual(quote['exchange_timezone'],'America/New_York')
        self.assertEqual(quote['report_as_of'],'2026-11-03T03:00+08:00')

    def test_morning_and_line_keep_unconfirmed_daily_price_label(self):
        now=datetime(2026,11,3,3,0,tzinfo=ZoneInfo('Asia/Taipei'))
        feed=dict(FEED,data_date='2026-11-02')
        quotes=[{'name':'S&P 500','date':'2026-11-02','close':102,'change_pct':2,'source':'Yahoo Finance'}]
        report=b.generate('morning',now,feed,PAPER,us_fn=lambda n:quotes,
                          global_fn=lambda n:quotes,news_fn=lambda n:[])
        self.assertEqual(report['status'],'ready')
        for block in report['blocks'][:2]:
            self.assertIn('日線參考價 102.00',block['items'][0])
            self.assertIn('未獨立驗證收盤',block['items'][0])
            self.assertNotIn(' 收盤 102.00',block['items'][0])
        body=line.payload(report,'U'+'a'*32)['messages'][0]['text']
        self.assertIn('日線參考價 102.00',body)
        self.assertIn('未獨立驗證收盤',body)
        self.assertEqual(report['us_market'],quotes)

    def retained_case(self):
        now=datetime(2026,11,2,8,55,tzinfo=ZoneInfo("Asia/Taipei"))
        feed=copy.deepcopy(FEED)
        feed["data_date"]="2026-10-30"
        feed["market"].update(mode="最近收盤",stale=True,historical_readonly=True,
                              no_new_picks=True,live_valid=False)
        prices={str(1000+i):100 for i in range(500)}
        prices["2344"]=58
        archive={"schema":1,"kind":"official_daily_close","days":{"2026-10-30":prices}}
        return now,feed,archive

    def test_monday_retained_close_generates_dated_readonly_morning_and_dispatch(self):
        now,feed,archive=self.retained_case()
        report=b.generate("morning",now,feed,PAPER,us_fn=lambda n: [],
                          global_fn=lambda n: [],news_fn=lambda n: [],archive=archive)
        self.assertEqual(report["status"],"ready")
        self.assertEqual(report["source_date"],"2026-10-30")
        self.assertIn("非今日選股",str(report))
        self.assertTrue(line.can_send(report,"morning",now,"true","token","U"+"a"*32)[0])
        self.assertNotIn("NEVER_PUBLIC",str(report))
        self.assertFalse(b.quality(feed,"close",now,archive)[0])

    def test_retained_baseline_requires_archive_and_matching_candidate_prices(self):
        now,feed,archive=self.retained_case()
        for bad in [None,{},dict(archive,kind="feed_observation"),dict(archive,days=[]),
                    dict(archive,days={"2026-10-30":{"2344":58}})]:
            with self.subTest(archive=bad):
                self.assertFalse(b.quality(feed,"morning",now,bad)[0])
        archive["days"]["2026-10-30"]["2344"]=59
        self.assertFalse(b.quality(feed,"morning",now,archive)[0])

    def test_retained_baseline_rejects_skipped_session_and_live_or_unmarked_feed(self):
        now,feed,archive=self.retained_case()
        self.assertFalse(b.quality(feed,"morning",now.replace(day=3),archive)[0])
        for field,value in [("live_valid",True),("no_new_picks",False),
                            ("historical_readonly",False),("close_count",True)]:
            bad=copy.deepcopy(feed);bad["market"][field]=value
            with self.subTest(field=field):
                self.assertFalse(b.quality(bad,"morning",now,archive)[0])

    def test_retained_baseline_respects_verified_typhoon_and_holiday_gap(self):
        now,feed,archive=self.retained_case()
        now=now.replace(month=10,day=27)
        feed["data_date"]="2026-10-22"
        archive["days"]["2026-10-22"]=archive["days"].pop("2026-10-30")
        self.assertTrue(b.quality(feed,"morning",now,archive)[0])

    def test_degraded_intraday_feed_uses_archive_without_unverified_scores_or_picks(self):
        now,feed,archive=self.retained_case()
        feed["market"].update(mode="資料過期",live_count=109,live_coverage_pct=5.5)
        feed["risk"]["reasons"]=["UNVERIFIED_RISK"]
        feed["sectors"][0]["name"]="UNVERIFIED_SECTOR"
        feed["attack"][0]["name"]="UNVERIFIED_PICK"
        report=b.generate("morning",now,feed,PAPER,us_fn=lambda n: [],
                          global_fn=lambda n: [],news_fn=lambda n: [],archive=archive)
        self.assertEqual(report["status"],"ready")
        self.assertEqual(report["source_date"],"2026-10-30")
        self.assertIn("評分與選股暫停",report["note"])
        self.assertNotIn("UNVERIFIED",str(report))
        self.assertNotIn("NEVER_PUBLIC",str(report))
        # Missing the expected preceding trading day cannot be masked by an older archive.
        report=b.generate("morning",now.replace(day=3),feed,PAPER,archive=archive)
        self.assertEqual(report["status"],"pending")

    def test_malformed_close_coverage_keeps_brief_pending(self):
        for count in (float("nan"), float("inf"), "1700", 500.5, {}, True):
            with self.subTest(count=count):
                feed = copy.deepcopy(FEED)
                feed["market"]["close_count"] = count
                self.assertEqual(b.generate("close", CLOSE, feed, PAPER)["status"], "pending")

    def test_retained_baseline_does_not_trust_coercible_coverage(self):
        now, feed, archive = self.retained_case()
        for count in ("1700", 500.5):
            with self.subTest(count=count):
                feed["market"]["close_count"] = count
                self.assertFalse(b.quality(feed, "morning", now, archive)[0])

    def test_ready_close_has_no_private_data(self):
        report=b.generate("close",CLOSE,FEED,PAPER)
        self.assertEqual(report["status"],"ready")
        self.assertIn("記憶體",str(report))
        self.assertIn("固定 +5%",str(report))
        self.assertNotIn("NEVER_PUBLIC",str(report))

    def test_close_stale_or_previous_day_fails_closed(self):
        feed=dict(FEED,data_date="2026-10-15")
        self.assertEqual(b.generate("close",CLOSE,feed,PAPER)["status"],"pending")
        feed=dict(FEED,market=dict(FEED["market"],stale=True))
        self.assertEqual(b.generate("close",CLOSE,feed,PAPER)["status"],"pending")
        feed=dict(FEED,market=dict(FEED["market"],close_count=2))
        self.assertEqual(b.generate("close",CLOSE,feed,PAPER)["status"],"pending")

    def test_morning_must_use_previous_close(self):
        at=CLOSE.replace(hour=8)
        self.assertEqual(b.generate("morning",at,FEED,PAPER)["status"],"pending")
        feed=dict(FEED,data_date="2026-10-15")
        report=b.generate("morning",at,feed,PAPER,us_fn=lambda n: [],global_fn=lambda n: [],news_fn=lambda n: [])
        self.assertEqual(report["status"],"ready")
        self.assertIn("暫無可信來源",str(report))
        self.assertNotIn("NEVER_PUBLIC",str(report))

    def test_brief_never_verifies_a_close_dated_on_a_confirmed_closure(self):
        for day in ("2026-10-23", "2026-10-26", "2026-11-15"):
            now = datetime.fromisoformat(day + "T18:00:00+08:00")
            forged_close = dict(FEED, data_date=day)
            for edition in ("close", "morning"):
                with self.subTest(day=day, edition=edition):
                    ok, note = b.quality(forged_close, edition, now)
                    self.assertFalse(ok)
                    self.assertIn("休市", note)

    def test_morning_rejects_an_older_close_when_a_session_is_missing(self):
        now = datetime(2026, 11, 16, 8, 30, tzinfo=ZoneInfo("Asia/Taipei"))
        older = dict(FEED, data_date="2026-11-12")
        latest = dict(FEED, data_date="2026-11-13")
        weekend = dict(FEED, data_date="2026-11-14")
        for snapshot in (older, weekend):
            with self.subTest(data_date=snapshot["data_date"]):
                self.assertFalse(b.quality(snapshot, "morning", now)[0])
        self.assertTrue(b.quality(latest, "morning", now)[0])

    def test_cross_market_quotes_use_exchange_timezone_and_keep_dates(self):
        now=datetime(2026,10,25,10,0,tzinfo=ZoneInfo("Asia/Taipei"))
        responses={}
        for code,tz,stamps in [
            ("^SOX","America/New_York",[datetime(2026,10,22,20,tzinfo=ZoneInfo("UTC")).timestamp(),datetime(2026,10,23,20,tzinfo=ZoneInfo("UTC")).timestamp()]),
            ("^N225","Asia/Tokyo",[datetime(2026,10,22,6,tzinfo=ZoneInfo("UTC")).timestamp(),datetime(2026,10,23,6,tzinfo=ZoneInfo("UTC")).timestamp()])
        ]:
            responses[code]={"chart":{"result":[{"meta":{"exchangeTimezoneName":tz},"timestamp":stamps,"indicators":{"quote":[{"close":[100,101]}]}}],"error":None}}
        def fake_get_url(url):
            for code,payload in responses.items():
                if urllib.parse.quote(code,safe="") in url: return json.dumps(payload)
            raise OSError("symbol unavailable")
        with mock.patch.object(b,"get_url",side_effect=fake_get_url):
            quotes=b.fetch_market_symbols((("^SOX","費城半導體"),("^N225","日經 225"),("^BAD","無效")),now)
        self.assertEqual([(x["name"],x["date"]) for x in quotes],[("費城半導體","2026-10-23"),("日經 225","2026-10-23")])
        self.assertTrue(all(x["source"]=="Yahoo Finance" for x in quotes))

    def test_morning_separates_core_us_and_cross_market_quotes(self):
        at=datetime(2026,10,24,9,0,tzinfo=ZoneInfo("Asia/Taipei"))
        feed=dict(FEED,data_date="2026-10-22")
        global_quotes=[{"name":"費城半導體","date":"2026-10-23","close":10779.46,"change_pct":0.44,"source":"Yahoo Finance"}]
        report=b.generate("morning",at,feed,PAPER,us_fn=lambda n: [],global_fn=lambda n: global_quotes,news_fn=lambda n: [])
        self.assertEqual(report["global_market"],global_quotes)
        self.assertIn("跨市場風險指標",str(report["blocks"]))
        self.assertIn("市場日 2026-10-23",str(report["blocks"]))

    def test_line_is_explicitly_opt_in(self):
        report=b.generate("close",CLOSE,FEED,PAPER)
        user="U"+"a"*32
        self.assertFalse(line.can_send(report,"close",CLOSE,"","token",user)[0])
        self.assertFalse(line.can_send(report,"close",CLOSE,"true","",user)[0])
        self.assertFalse(line.can_send(report,"morning",CLOSE,"true","token",user)[0])
        self.assertTrue(line.can_send(report,"close",CLOSE,"true","token",user)[0])
        self.assertNotIn("NEVER_PUBLIC",str(line.payload(report,user)))

    def test_weekend_preserves_last_verified_close(self):
        saturday=datetime(2026,10,17,18,20,tzinfo=ZoneInfo("Asia/Taipei"))
        friday=b.generate("close",CLOSE,FEED,PAPER)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            feed_path=root/"system.json"
            paper_path=root/"paper.json"
            output=root/"brief.json"
            feed_path.write_text(json.dumps(FEED,ensure_ascii=False),encoding="utf-8")
            paper_path.write_text(json.dumps(PAPER,ensure_ascii=False),encoding="utf-8")
            output.write_text(json.dumps({"schema":1,"morning":None,"close":friday},ensure_ascii=False),encoding="utf-8")
            checked=b.build("close",saturday,feed_path,paper_path,output)
            saved=json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(checked["status"],"pending")
            self.assertEqual(saved["close"]["date"],"2026-10-16")
            self.assertEqual(saved["close"]["status"],"ready")
            self.assertEqual(saved["checks"]["close"]["date"],"2026-10-17")
            self.assertEqual(saved["checks"]["close"]["status"],"pending")

    def test_quota_authorization_does_not_follow_redirect(self):
        import io
        class Response(io.BytesIO):
            status = 200
        response = Response(b'{"type":"limited","value":200}')
        with mock.patch.object(line, 'open_line_request', return_value=response) as open_url:
            line.api_get("/v2/bot/message/quota", "private-token")
        request = open_url.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer private-token")
        redirect = line.urllib.request.HTTPRedirectHandler().redirect_request(
            request, None, 302, "Found", {}, "https://example.net/quota")
        self.assertIsNone(redirect.get_header("Authorization"))

    def test_quota_only_free_plan(self):
        real=line.api_get
        try:
            line.api_get=lambda url,t: {"type":"limited","value":200} if url.endswith("/quota") else {"totalUsage":54}
            self.assertTrue(line.quota_ok("token",55))
            self.assertFalse(line.quota_ok("token",54))
            line.api_get=lambda url,t: {"type":"limited","value":3000} if url.endswith("/quota") else {"totalUsage":0}
            self.assertFalse(line.quota_ok("token"))
        finally:
            line.api_get=real

class PrecloseAttestationTests(unittest.TestCase):
    def test_next_day_preopen_close_check_names_latest_completed_session(self):
        feed = copy.deepcopy(FEED)
        feed['data_date'] = '2026-12-21'
        feed['market'].update(mode='最近收盤', stale=True,
                              market_data_as_of='2026-12-21')
        now = datetime.fromisoformat('2026-12-22T01:05:00+08:00')
        ok, note = b.quality(feed, 'close', now)
        self.assertFalse(ok)
        self.assertEqual(note, '今日官方收盤尚未就緒；最新 2026-12-21')

    def test_same_day_close_metadata_cannot_attest_an_unfinished_session(self):
        feed = copy.deepcopy(FEED)
        feed['data_date'] = '2026-11-27'
        for clock in ('08:59:00', '09:00:00', '10:00:00', '13:29:59'):
            for edition in ('morning', 'close'):
                with self.subTest(clock=clock, edition=edition):
                    now = datetime.fromisoformat('2026-11-27T' + clock + '+08:00')
                    ok, note = b.quality(feed, edition, now)
                    self.assertFalse(ok)
                    self.assertIn('收盤', note)

    def test_completed_session_and_previous_morning_baseline_still_qualify(self):
        feed = copy.deepcopy(FEED)
        feed['data_date'] = '2026-11-27'
        for clock in ('13:30:00', '18:10:00'):
            now = datetime.fromisoformat('2026-11-27T' + clock + '+08:00')
            self.assertTrue(b.quality(feed, 'close', now)[0])
        feed['data_date'] = '2026-11-26'
        self.assertTrue(b.quality(feed, 'morning',
            datetime.fromisoformat('2026-11-27T08:55:00+08:00'))[0])

    def test_preclose_build_keeps_previous_verified_close_and_pending_receipt(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            feed = copy.deepcopy(FEED)
            feed['data_date'] = '2026-11-27'
            prior = {'close': {'date': '2026-11-26', 'status': 'ready',
                               'title': 'previous verified close'}}
            for name, data in [('feed', feed), ('paper', {}), ('archive', {}), ('brief', prior)]:
                (root / name).write_text(json.dumps(data))
            now = datetime.fromisoformat('2026-11-27T10:00:00+08:00')
            checked = b.build('close', now, root/'feed', root/'paper', root/'brief', root/'archive')
            published = json.loads((root/'brief').read_text())
            self.assertEqual(checked['status'], 'pending')
            self.assertEqual(published['checks']['close']['status'], 'pending')
            self.assertEqual(published['close'], prior['close'])
            self.assertFalse(line.can_send(checked, 'close', now, 'true', 'fake', 'fake')[0])

    def test_closed_day_close_check_explains_closure_and_preserves_report(self):
        for day, reason in (('2026-12-25', '行憲紀念日'),
                            ('2026-12-26', '週末例假日')):
            with self.subTest(day=day), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                now = datetime.fromisoformat(day + 'T05:52:00+08:00')
                feed = copy.deepcopy(FEED)
                feed['data_date'] = '2026-12-24'
                feed['market'].update(mode='最近收盤', stale=True,
                                      market_data_as_of='2026-12-24')
                previous = {'date': '2026-12-24', 'status': 'ready'}
                for name, data in [('feed', feed), ('paper', {}), ('archive', {}),
                                   ('brief', {'close': previous})]:
                    (root / name).write_text(json.dumps(data))
                checked = b.build('close', now, root/'feed', root/'paper',
                                  root/'brief', root/'archive')
                published = json.loads((root/'brief').read_text())
                self.assertEqual(checked['status'], 'pending')
                self.assertEqual(published['checks']['close']['note'],
                                 f'今日休市（{reason}）；資料基準日 2026-12-24')
                self.assertEqual(published['close'], previous)
                self.assertFalse(line.can_send(checked, 'close', now, 'true',
                                               'token', 'U' + 'a'*32)[0])

if __name__=="__main__": unittest.main()
