"""Guard against stale or thin intraday LINE alerts."""
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from scripts.send_line_alert import trusted_live, build_alert, live_gate_reasons

TZ = ZoneInfo("Asia/Taipei")
NOW = datetime(2026, 10, 20, 10, 15, tzinfo=TZ)


def feed():
    return {
        "data_date": "2026-10-20",
        "updated_at": "2026-10-20 10:10",
        "market": {
            "mode": "盤中即時",
            "stale": False,
            "live_valid": True,
            "live_count": 700,
            "close_count": 2000,
        },
        "risk": {"as_of": "2026-10-20", "level": "red", "score": 85, "reasons": ["測試風險"]},
    }


class IntradayLineAlertTests(unittest.TestCase):
    def test_verified_live_feed_can_build_risk_alert(self):
        self.assertTrue(trusted_live(feed(), NOW))
        self.assertEqual(build_alert(feed(), NOW)["edition"], "intraday_risk")

    def test_explicit_source_date_must_match_today_before_building_alert(self):
        for source_day in ("2026-10-19", "2026-10-21", None, "", 20261020,
                           True, [], {}, "2026-10-20T10:10:00+08:00"):
            document = feed()
            document["market"]["market_data_as_of"] = source_day
            with self.subTest(source_day=source_day):
                self.assertIn("行情來源日期與今天不符", live_gate_reasons(document, NOW))
                self.assertFalse(trusted_live(document, NOW))
                self.assertIsNone(build_alert(document, NOW))
        document = feed()
        document["market"]["market_data_as_of"] = "2026-10-20"
        self.assertIsNotNone(build_alert(document, NOW))
        self.assertIsNotNone(build_alert(feed(), NOW), "legacy absent source field remains supported")

    def test_confirmed_weekday_closure_blocks_even_a_fresh_red_alert(self):
        for day in (23, 26):
            now = NOW.replace(day=day)
            document = feed()
            document["data_date"] = now.date().isoformat()
            document["updated_at"] = now.strftime("%Y-%m-%d 10:00")
            document["risk"]["as_of"] = document["data_date"]
            with self.subTest(day=day):
                self.assertIn("交易所休市", live_gate_reasons(document, now))
                self.assertIsNone(build_alert(document, now))

    def test_ten_minute_boundary_and_old_red_risk_are_suppressed(self):
        f = feed()
        f["updated_at"] = "2026-10-20 10:05"
        self.assertTrue(trusted_live(f, NOW), "exactly ten minutes is eligible")
        f["updated_at"] = "2026-10-20 10:04"
        self.assertIn("行情更新已延遲 11 分鐘", live_gate_reasons(f, NOW))
        self.assertFalse(trusted_live(f, NOW))
        self.assertIsNone(build_alert(f, NOW))

    def test_rejects_false_or_insufficient_breadth(self):
        for fields in (
            {"live_count": 699, "live_coverage_pct": 100},
            {"live_count": 699.9}, {"live_count": 2001},
            {"close_count": None}, {"close_count": "2000"},
            {"historical_readonly": True}, {"session_status": "休市"},
            {"actionable": False},
        ):
            with self.subTest(fields=fields):
                f = feed()
                f["market"].update(fields)
                self.assertFalse(trusted_live(f, NOW))
                self.assertIsNone(build_alert(f, NOW))

    def test_stale_or_unverified_feed_never_sends(self):
        mutations = [
            ("data_date", "2026-10-19"),
            ("updated_at", "2026-10-20 09:00"),
        ]
        for key, value in mutations:
            with self.subTest(key=key):
                f = feed()
                f[key] = value
                self.assertIsNone(build_alert(f, NOW))
        for key, value in [
            ("live_valid", False), ("live_count", 499),
            ("stale", True), ("mode", "今日收盤")
        ]:
            with self.subTest(key=key):
                f = feed()
                f["market"][key] = value
                self.assertIsNone(build_alert(f, NOW))

    def test_rejects_older_risk_and_preopen_snapshot(self):
        dated = feed()
        dated["risk"]["as_of"] = dated["data_date"]
        self.assertIsNotNone(build_alert(dated, NOW))
        dated["risk"]["as_of"] = "2026-10-19"
        self.assertIsNone(build_alert(dated, NOW))

        preopen = feed()
        preopen["updated_at"] = "2026-10-20 08:59"
        opened = datetime(2026, 10, 20, 9, 5, tzinfo=TZ)
        self.assertIsNone(build_alert(preopen, opened))

    def test_after_close_does_not_send_intraday_alert(self):
        self.assertIsNone(build_alert(feed(), datetime(2026, 10, 20, 14, 0, tzinfo=TZ)))

    def test_low_coverage_reports_exact_blocking_reason(self):
        f = feed()
        f["market"].update({"mode": "資料過期", "live_valid": False, "live_count": 132, "stale": True})
        f["data_date"] = "TWSE:2026-10-27 / TPEx:2026-10-27"
        reasons = live_gate_reasons(f, NOW)
        self.assertTrue(any("132/500" in reason for reason in reasons))
        self.assertTrue(any("不是盤中即時" in reason for reason in reasons))
        self.assertTrue(any("資料日" in reason for reason in reasons))
        self.assertFalse(trusted_live(f, NOW))
        self.assertIsNone(build_alert(f, NOW))


if __name__ == "__main__":
    unittest.main()
