import unittest
from datetime import date

from scripts.validate_market_session import validate_session


class MarketSessionValidationTests(unittest.TestCase):
    def feed(self, day="2026-10-22"):
        return {
            "updated_at": "2026-10-27 14:20",
            "data_date": day,
            "summary": "交易日官方收盤待驗證",
            "risk": {"actionable": False},
            "market": {
                "session_status": "交易日資料待驗證",
                "mode": "最近收盤",
                "stale": True,
                "historical_readonly": True,
                "next_expected_session": None,
                "brief": "最近有效收盤，今日選股暫停",
            },
        }

    def test_reopened_market_clears_prior_holiday(self):
        self.assertTrue(validate_session(self.feed(), date(2026, 10, 27)))

    def test_old_holiday_status_is_rejected(self):
        feed = self.feed()
        feed["market"]["session_status"] = "休市"
        feed["summary"] = "今日休市：光復節補假"
        with self.assertRaisesRegex(ValueError, "Stale holiday"):
            validate_session(feed, date(2026, 10, 27))

    def test_old_next_session_date_is_rejected(self):
        feed = self.feed()
        feed["market"]["next_expected_session"] = "2026-10-27"
        with self.assertRaisesRegex(ValueError, "next session"):
            validate_session(feed, date(2026, 10, 27))

    def test_historical_close_cannot_be_fresh(self):
        feed = self.feed()
        feed["market"]["stale"] = False
        with self.assertRaisesRegex(ValueError, "read-only"):
            validate_session(feed, date(2026, 10, 27))

    def test_confirmed_holiday_is_valid(self):
        feed = self.feed()
        feed["market"]["session_status"] = "休市"
        feed["summary"] = "今日休市：光復節補假"
        self.assertTrue(validate_session(feed, date(2026, 10, 26)))

    def test_future_or_malformed_price_dates_are_rejected(self):
        today = date(2026, 10, 27)
        for value in ("2026-10-28", "20261022", "2026-10-99"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_session(self.feed(value), today)

    def test_closure_cannot_claim_same_day_execution_data(self):
        today = date(2026, 10, 26)
        feed = self.feed()
        feed["market"]["session_status"] = "休市"
        for market in ({"live_valid": True}, {"post_close_refresh": True}):
            with self.subTest(market=market), self.assertRaises(ValueError):
                validate_session({**feed, "market": {**feed["market"], **market}}, today)
        with self.assertRaises(ValueError):
            validate_session({**feed, "data_date": today.isoformat()}, today)

    def test_market_source_date_cannot_contradict_feed_price_date(self):
        feed = self.feed("2026-10-27")
        feed["market"].update(mode="今日收盤", stale=False, historical_readonly=False,
                              market_data_as_of="2026-10-22")
        with self.assertRaisesRegex(ValueError, "Market source date"):
            validate_session(feed, date(2026, 10, 27))

    def test_current_close_cannot_be_stale_readonly_or_live(self):
        for stale, readonly, live in ((True, False, False), (False, True, False), (False, False, True)):
            feed = self.feed("2026-10-27")
            feed["market"].update(mode="今日收盤", stale=stale, historical_readonly=readonly, live_valid=live)
            with self.subTest(stale=stale, readonly=readonly, live=live), self.assertRaisesRegex(ValueError, "Current close"):
                validate_session(feed, date(2026, 10, 27))

    def test_historical_snapshot_cannot_claim_verified_live_prices(self):
        feed = self.feed()
        feed["market"]["live_valid"] = True
        with self.assertRaisesRegex(ValueError, "Historical prices"):
            validate_session(feed, date(2026, 10, 27))

    def test_failed_same_day_close_recheck_requires_all_safety_gates(self):
        today=date(2026,10,27)
        feed=self.feed(today.isoformat())
        feed["market"].update(session_status="收盤重驗失敗",mode="最近收盤",
                              stale=True,historical_readonly=True,live_valid=False,no_new_picks=True)
        self.assertTrue(validate_session(feed,today))
        for key,value in (("stale",False),("historical_readonly",False),("live_valid",True),("no_new_picks",False),("mode","今日收盤")):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError,"Failed close recheck"):
                validate_session({**feed,"market":{**feed["market"],key:value}},today)
        with self.assertRaisesRegex(ValueError,"Failed close recheck"):
            validate_session({**feed,"risk":{"actionable":True}},today)

    def test_current_verified_close(self):
        feed = self.feed("2026-10-27")
        feed["market"].update({"mode": "今日收盤", "stale": False, "historical_readonly": False})
        self.assertTrue(validate_session(feed, date(2026, 10, 27)))


if __name__ == "__main__":
    unittest.main()
