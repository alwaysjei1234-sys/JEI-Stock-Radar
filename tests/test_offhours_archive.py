"""JEI official-close archive regression: keep non-trading days read-only and history clean."""
import importlib.util
import json
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
SPEC=importlib.util.spec_from_file_location("market_under_test",ROOT/"scripts/update_system.py")
MOD=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)
TAIPEI=ZoneInfo("Asia/Taipei")
FRIDAY=datetime(2026,10,16,17,10,tzinfo=TAIPEI)
SUNDAY=datetime(2026,10,18,7,29,tzinfo=TAIPEI)

def verified():
    return {
        "data_date":"2026-10-16","updated_at":"2026-10-16 17:10",
        "market":{"mode":"今日收盤","stale":False,"close_count":1954,"live_valid":False},
        "holdings":{},"attack":[{"code":"2330","score":88}],"sectors":[{"name":"記憶體"}],
        "patterns":{"status":"ready"},"risk":{"score":26,"label":"正常"}
    }

def market_latest_date(history):
    # The archive can advance on any verified trading day; never pin to yesterday.
    return max(x["date"] for x in history)

class OffhoursArchiveTests(unittest.TestCase):
    def test_weekend_preserves_original_close_and_never_claims_live(self):
        old=verified()
        after=MOD.validated_previous_close(old,SUNDAY)
        self.assertIsNotNone(after)
        self.assertEqual(after["data_date"],"2026-10-16")
        self.assertEqual(after["updated_at"],"2026-10-16 17:10")
        self.assertEqual(after["market"]["mode"],"最近收盤")
        self.assertTrue(after["market"]["historical_readonly"])
        self.assertTrue(after["market"]["stale"])
        self.assertEqual(after["market"]["last_checked_at"],"2026-10-18 07:29")
        self.assertEqual(len(after["attack"]),1)
        self.assertEqual(after["patterns"]["status"],"ready")
        self.assertNotIn("last_checked_at",old["market"],"old dict must not be mutated")
        next_session=MOD.validated_previous_close(after,datetime(2026,10,19,9,5,tzinfo=TAIPEI))
        self.assertTrue(next_session["market"]["historical_readonly"],"Monday research remains non-live")

    def test_next_day_disables_actionable_risk_without_rewriting_original(self):
        old=verified()
        old["risk"].update(actionable=True,as_of="2026-10-16")
        old["market"].update(no_new_picks=False,live_valid=True)
        original=json.loads(json.dumps(old))
        after=MOD.validated_previous_close(old,SUNDAY)
        self.assertFalse(after["risk"]["actionable"])
        self.assertEqual(after["risk"]["as_of"],old["data_date"])
        self.assertEqual(after["risk"]["score"],old["risk"]["score"])
        self.assertTrue(after["market"]["no_new_picks"])
        self.assertFalse(after["market"]["live_valid"])
        self.assertEqual(after["updated_at"],old["updated_at"])
        self.assertEqual(after["attack"],old["attack"])
        self.assertEqual(old,original)
        again=MOD.validated_previous_close(after,SUNDAY+timedelta(hours=1))
        self.assertFalse(again["risk"]["actionable"])

    def test_same_day_retention_preserves_verified_actionability(self):
        old=verified()
        old["risk"]["actionable"]=True
        after=MOD.validated_previous_close(old,FRIDAY+timedelta(minutes=20))
        self.assertTrue(after["risk"]["actionable"])
        self.assertEqual(after["market"]["mode"],"今日收盤")
        self.assertFalse(after["market"]["historical_readonly"])

    def test_weekend_preserves_verified_empty_candidate_lists(self):
        old=verified()
        for group in ("attack","next","monster"):
            old[group]=[]
        original=json.loads(json.dumps(old))
        after=MOD.validated_previous_close(old,SUNDAY)
        self.assertIsNotNone(after)
        for group in ("attack","next","monster"):
            self.assertEqual(after[group],[])
        self.assertTrue(after["market"]["no_new_picks"])
        self.assertFalse(after["risk"]["actionable"])
        self.assertEqual(old,original)

    def test_archive_date_key_never_substitutes_today_for_stale_or_invalid_data(self):
        self.assertEqual(MOD.verified_archive_date("2026-10-27"),"2026-10-27")
        for invalid in ("TWSE:2026-10-28 / TPEx:2026-10-27","2026-10-32",
                        "2026-02-30","1151028","",None):
            with self.subTest(invalid=invalid):
                self.assertIsNone(MOD.verified_archive_date(invalid))
        source=(ROOT/"scripts/update_system.py").read_text(encoding="utf-8")
        self.assertIn("date_key=verified_archive_date(raw_date)",source)
        self.assertIn("date_key is not None and source_is_today",source)

    def test_newest_shared_official_close_advances_only_off_hours(self):
        self.assertEqual(MOD.latest_shared_close_date(
            {"2026-10-22"},{"2026-10-22"},"2026-10-25","2026-10-21",False,"2026-10-25"),"2026-10-22")
        self.assertIsNone(MOD.latest_shared_close_date(
            {"2026-10-22"},{"2026-10-22"},"2026-10-25","2026-10-22",False,"2026-10-25"))
        self.assertIsNone(MOD.latest_shared_close_date(
            {"2026-10-22"},{"2026-10-22"},"2026-10-25","2026-10-21",True,"2026-10-25"))
        self.assertEqual(MOD.normalize_exchange_date("115/10/22"),"2026-10-22")
        self.assertEqual(MOD.normalize_exchange_date("20261022"),"2026-10-22")

    def test_reject_incomplete_stale_fake_private_or_expired_snapshots(self):
        base=verified()
        cases=[
            {**base,"data_date":"TWSE:1151016 / TPEx:1151016"},
            {**base,"data_date":"2026-10-18"},
            {**base,"updated_at":"2026-10-16 10:00"},
            {**base,"updated_at":"2026-10-18 17:10"},
            {**base,"market":{**base["market"],"stale":True}},
            {**base,"market":{**base["market"],"stale":True,"historical_readonly":True},"updated_at":"2026-10-18 16:29"},
            {**base,"market":{**base["market"],"mode":"盤中即時"}},
            {**base,"market":{**base["market"],"close_count":499}},
            {**base,"market":{**base["market"],"close_count":True}},
            {**base,"holdings":{"PRIVATE":{"cost":1000,"shares":10}}},
            {**base,"attack":None},
            None
        ]
        for case in cases:
            with self.subTest(data=str(case)[:120]):
                self.assertIsNone(MOD.validated_previous_close(case,SUNDAY))
        self.assertIsNone(MOD.validated_previous_close(base,FRIDAY-timedelta(minutes=2)))
        self.assertIsNone(MOD.validated_previous_close(base,SUNDAY+timedelta(days=8)))

    def test_checked_in_market_snapshot_is_valid_nontrading_archive(self):
        market=json.loads((ROOT/"remote/system.json").read_text(encoding="utf-8"))
        self.assertRegex(market["data_date"],r"^\d{4}-\d{2}-\d{2}$")
        updated=datetime.strptime(market["updated_at"],"%Y-%m-%d %H:%M").replace(tzinfo=TAIPEI)
        data_day=datetime.strptime(market["data_date"],"%Y-%m-%d").date()
        self.assertGreaterEqual(updated.date(),data_day)
        self.assertGreaterEqual(market["market"]["close_count"],500)
        self.assertTrue(MOD.is_safe_public_holdings(market["holdings"]))
        self.assertTrue(all("cost" not in row and "shares" not in row and "pnl" not in row
                            for row in market["holdings"].values()))
        if market["market"].get("retained_intraday_snapshot") is not None:
            # An outage retains the original verified intraday research lists;
            # validate its provenance and read-only gates instead of erasing them.
            checked=datetime.strptime(market["market"]["status_updated_at"],
                                      "%Y-%m-%d %H:%M").replace(tzinfo=TAIPEI)
            retained=MOD.retained_intraday_snapshot(market,checked,{})
            self.assertIsNotNone(retained)
            self.assertEqual(market["market"]["mode"],"資料過期")
            self.assertFalse(market["market"]["live_valid"])
            self.assertFalse(market["risk"]["actionable"])
            self.assertTrue(market["market"]["no_new_picks"])
            self.assertTrue(market["market"]["historical_readonly"])
            self.assertTrue(market["market"]["stale"])
            self.assertEqual(retained["updated_at"],market["updated_at"])
            for group in ("attack","next","monster"):
                self.assertEqual(retained[group],market[group])
        elif market["market"]["mode"]=="資料過期":
            # A mixed-source feed is valid only as explicitly non-actionable
            # historical research; it must never mint today's stock picks.
            self.assertTrue(market["market"]["stale"])
            self.assertTrue(market["market"]["historical_readonly"])
            self.assertTrue(market["market"].get("no_new_picks"))
            self.assertEqual(market["attack"],[])
            self.assertEqual(market["next"],[])
            self.assertEqual(market["monster"],[])
            self.assertFalse(market["risk"].get("actionable",True))
            self.assertNotEqual(market["risk"]["level"],"green")
        elif market["market"]["mode"]=="盤中即時":
            # A verified live sample is not an official close archive. Formal
            # picks may legitimately be empty; require actual quote coverage.
            self.assertTrue(market["market"]["live_valid"])
            self.assertFalse(market["market"]["stale"])
            self.assertGreaterEqual(market["market"]["live_count"],500)
            self.assertGreaterEqual(market["market"]["live_coverage_pct"],35)
            self.assertEqual(updated.date(),data_day)
            self.assertIsNone(MOD.validated_previous_close(market,updated+timedelta(minutes=1)))
        else:
            # updated_at may deliberately preserve the original quote time.
            # Cross-day status is evaluated at its separate check timestamp.
            checked=datetime.strptime(market["market"].get("status_updated_at") or
                                      market["market"].get("last_checked_at") or
                                      market["updated_at"],"%Y-%m-%d %H:%M").replace(tzinfo=TAIPEI)
            self.assertGreaterEqual(checked,updated)
            failed_recheck=market["market"].get("session_status")=="收盤重驗失敗"
            if failed_recheck:
                self.assertEqual(checked.date(),data_day)
                self.assertEqual(market["market"]["mode"],"最近收盤")
                self.assertIs(market["market"]["live_valid"],False)
            readonly=checked.date()!=data_day or failed_recheck
            self.assertEqual(market["market"]["historical_readonly"],readonly)
            self.assertEqual(market["market"]["stale"],readonly)
            if readonly:
                self.assertTrue(market["market"]["no_new_picks"])
                self.assertFalse(market["risk"]["actionable"])
                self.assertEqual(market["risk"]["as_of"],market["data_date"])
            # A verified close can legitimately have no formal candidates.
            # Require the list schema and exact retention, never a buy signal.
            self.assertIsInstance(market["attack"],list)
            self.assertGreater(len(market["sectors"]),0)
            retained=MOD.validated_previous_close(market,checked+timedelta(minutes=1))
            self.assertIsNotNone(retained)
            self.assertEqual(retained["attack"],market["attack"])
            self.assertEqual(retained["market"]["historical_readonly"],readonly)

    def test_same_day_failed_recheck_cannot_restore_freshness(self):
        old=verified()
        old["market"].update(mode="最近收盤",session_status="收盤重驗失敗",
                            stale=True,historical_readonly=True,live_valid=False,no_new_picks=True)
        old["risk"].update(actionable=False,as_of=old["data_date"])
        original=json.loads(json.dumps(old))
        again=MOD.validated_previous_close(old,FRIDAY+timedelta(hours=1))
        self.assertIsNotNone(again)
        self.assertTrue(again["market"]["stale"])
        self.assertTrue(again["market"]["historical_readonly"])
        self.assertTrue(again["market"]["no_new_picks"])
        self.assertFalse(again["risk"]["actionable"])
        self.assertEqual(again["updated_at"],old["updated_at"])
        self.assertEqual(old,original)
        for key,value in (("stale",False),("historical_readonly",False),("live_valid",True),("no_new_picks",False),("mode","今日收盤")):
            with self.subTest(key=key):
                self.assertIsNone(MOD.validated_previous_close({**old,"market":{**old["market"],key:value}},FRIDAY+timedelta(hours=1)))
        self.assertIsNone(MOD.validated_previous_close({**old,"risk":{"actionable":True}},FRIDAY+timedelta(hours=1)))

    def test_no_weekend_candle_in_published_history(self):
        history=json.loads((ROOT/"remote/history.json").read_text(encoding="utf-8"))
        self.assertFalse(any(x.get("date") in ("2026-10-17","2026-10-18") for x in history))
        dates=[datetime.fromisoformat(row["date"]).date() for row in history]
        self.assertEqual(dates,sorted(set(dates)),"archive dates must be strictly increasing and unique")
        self.assertLessEqual(dates[-1],datetime.now(TAIPEI).date(),"archive cannot contain future candles")
        self.assertTrue(all(MOD.closure_reason(day) is None for day in dates),
                        "weekends, scheduled holidays and confirmed typhoon closures cannot have candles")
        self.assertTrue(all(len(row.get("prices") or {})>=500 for row in history),
                        "every archived day needs sufficient official price coverage")
        source=(ROOT/"scripts/update_system.py").read_text(encoding="utf-8")
        self.assertIn("if official_close_verified:",source)
        self.assertIn("history=update_history(history,date_key",source)
        self.assertLess(source.index("if official_close_verified:"),source.index("history=update_history(history,date_key"))
        self.assertIn("if retained is not None:",source)
        self.assertIn('"status":"archived_close_only"',source)

    def test_close_workflows_retry_in_archive_then_paper_order(self):
        archive=(ROOT/".github/workflows/archive-daily-picks.yml").read_text(encoding="utf-8")
        paper=(ROOT/".github/workflows/update-paper-performance.yml").read_text(encoding="utf-8")
        self.assertIn("- cron: '30 15 * * 1-5'",archive)
        self.assertIn("- cron: '50 15 * * 1-5'",paper)
        self.assertNotIn("- cron: '30 15 * * 1-5'",paper)

    def test_every_pick_snapshot_has_full_official_close_archive(self):
        snapshots=ROOT/"data/pick_snapshots"
        for path in sorted(snapshots.glob("????-??-??.json")):
            day=path.stem
            with self.subTest(day=day):
                snapshot=json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(snapshot.get("data_date"),day)
                if day == "2026-10-22":
                    self.assertEqual(snapshot.get("captured_at"),"2026-10-22 20:22")
                    self.assertEqual(snapshot.get("source_feed_commit"),"f40ced6e")
                self.assertTrue(all(p.get("as_of")==day for p in snapshot.get("picks",[])))
                close_path=ROOT/"data/feed_closes"/(day+".json")
                self.assertTrue(close_path.is_file(),f"missing close archive for {day}")
                archive=json.loads(close_path.read_text(encoding="utf-8"))
                self.assertEqual(archive.get("schema"),1)
                self.assertEqual(archive.get("kind"),"official_daily_close")
                self.assertEqual(archive.get("data_date"),day)
                self.assertIn(day,archive.get("days",{}))
                quotes=archive["days"][day]
                coverage=sum(isinstance(v,(int,float)) and not isinstance(v,bool) and v>0 for v in quotes.values())
                self.assertGreaterEqual(coverage,500)
                self.assertEqual(archive.get("coverage_count"),coverage)

if __name__=="__main__":
    unittest.main()
