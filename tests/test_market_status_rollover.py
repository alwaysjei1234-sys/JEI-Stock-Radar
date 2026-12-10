import json
from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from scripts.build_daily_brief import build, closure_readonly_feed
from scripts.validate_market_session import validate_session

TZ = ZoneInfo('Asia/Taipei')
SATURDAY = datetime(2026, 12, 5, 1, 5, tzinfo=TZ)


class ClosureStatusRolloverTests(unittest.TestCase):
    def fixture(self):
        return {'schema': 4, 'updated_at': '2026-12-04 21:38',
                'data_date': '2026-12-04', 'source_data_date': '2026-12-04',
                'summary': '今日收盤', 'attack': [{'code': '1234', 'price': 42}],
                'risk': {'score': 97, 'as_of': '2026-12-04', 'actionable': True},
                'market': {'mode': '今日收盤', 'session_status': '已驗證',
                           'last_checked_at': '2026-12-04 21:38',
                           'close_count': 1948, 'live_count': 0, 'live_valid': False,
                           'stale': False, 'historical_readonly': False,
                           'post_close_refresh': False}}

    def run_build(self, feed, now=SATURDAY):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'system.json'
            path.write_bytes(feed if isinstance(feed, bytes) else json.dumps(feed).encode())
            with patch('scripts.build_daily_brief.get_url', side_effect=AssertionError('no network')):
                build('close', now, feed_path=path, paper_path=root/'paper.json',
                      output_path=root/'brief.json', archive_path=root/'archive.json')
            first = path.read_bytes()
            return json.loads(first), first

    def test_friday_close_rolls_to_readonly_on_saturday_without_quote_refresh(self):
        original = self.fixture()
        actual, _ = self.run_build(original)
        self.assertTrue(validate_session(actual, SATURDAY.date()))
        self.assertEqual(actual['market']['session_status'], '休市')
        for key in ('updated_at', 'data_date', 'source_data_date', 'attack'):
            self.assertEqual(actual[key], original[key])
        self.assertEqual(actual['market']['last_checked_at'], original['market']['last_checked_at'])
        self.assertEqual(actual['market']['close_count'], 1948)
        self.assertTrue(actual['market']['no_new_picks'])
        self.assertFalse(actual['risk']['actionable'])
        self.assertEqual(actual['risk']['score'], 97)
        self.assertEqual(original, self.fixture())

    def test_rollover_is_idempotent_and_does_not_claim_new_price_checks(self):
        first, raw = self.run_build(self.fixture())
        second, rerun = self.run_build(raw, SATURDAY.replace(hour=2))
        self.assertEqual(second, first)
        self.assertEqual(rerun, raw)

    def test_open_day_future_or_same_day_prices_are_untouched(self):
        for now, day in ((SATURDAY.replace(day=7), '2026-12-04'),
                         (SATURDAY, '2026-12-05'), (SATURDAY, '2026-12-06')):
            feed = self.fixture()
            feed['data_date'] = day
            actual, _ = self.run_build(feed, now)
            self.assertEqual(actual, feed)

    def test_no_intraday_snapshot_is_promoted_to_official_close(self):
        feed = self.fixture()
        feed['market']['mode'] = '盤中即時'
        actual, _ = self.run_build(feed)
        self.assertEqual(actual, feed)

    def test_calendar_holiday_sets_next_expected_session(self):
        feed = self.fixture()
        actual, _ = self.run_build(feed, SATURDAY.replace(day=25))
        self.assertTrue(validate_session(actual, SATURDAY.replace(day=25).date()))
        self.assertEqual(actual['market']['next_expected_session'], '2026-12-28')

    def test_publish_shell_stages_system_json_with_report(self):
        workflow = (Path(__file__).resolve().parents[1]/'.github/workflows/jei-daily-brief.yml').read_text()
        publish = workflow.split('      - name: Publish verified report\n', 1)[1].split('      - name:', 1)[0]
        self.assertIn('git add remote/brief.json remote/system.json', publish)


    def test_malformed_input_and_naive_clock_cannot_upgrade_data(self):
        for feed in (None, [], {}, {'schema': 4, 'market': None},
                     {**self.fixture(), 'data_date': 'bad'}):
            self.assertIs(closure_readonly_feed(feed, SATURDAY), feed)
        with self.assertRaises(ValueError):
            closure_readonly_feed(self.fixture(), SATURDAY.replace(tzinfo=None))

    def test_input_timezone_is_converted_before_checking_closure(self):
        from datetime import timezone
        actual = closure_readonly_feed(self.fixture(), SATURDAY.astimezone(timezone.utc))
        self.assertEqual(actual['market']['session_status'], '休市')
