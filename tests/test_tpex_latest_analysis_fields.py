"""A dated official OpenAPI fallback must preserve supplied analysis fields."""
import copy
from datetime import date, datetime
import unittest
from unittest.mock import patch

from scripts import update_system as u


class TpexLatestAnalysisFieldsTests(unittest.TestCase):
    day = date(2026, 12, 10)

    def snapshot(self):
        return [{'Date': '1151210', 'SecuritiesCompanyCode': str(3000 + i),
                 'CompanyName': 'Synthetic stock', 'Close': '42.5', 'Change': '-0.5',
                 'Open': '43', 'High': '44', 'Low': '42',
                 'TradingShares': '1000000', 'TransactionAmount': '42500000'}
                for i in range(550)]

    def test_complete_official_rows_keep_ohlcv_change_name_and_exact_date(self):
        source = self.snapshot()
        original = copy.deepcopy(source)
        rows = u.parse_tpex_latest_snapshot(source, self.day)
        self.assertEqual(sum(bool(u.stock_only(r)) for r in rows), 550)
        row = rows[0]
        self.assertEqual((row['date'], row['market'], row['name']),
                         ('2026-12-10', 'TPEX', 'Synthetic stock'))
        self.assertEqual((row['open'], row['high'], row['low']), (43, 44, 42))
        self.assertEqual((row['volume'], row['value']), (1000000, 42500000))
        self.assertAlmostEqual(row['pct'], -0.5 / 43 * 100)
        self.assertEqual(source, original)

    def test_close_only_or_invalid_analysis_fields_remain_price_only(self):
        for field, value in [('Change', None), ('High', 'NaN'),
                             ('TradingShares', '-1'), ('TransactionAmount', None)]:
            with self.subTest(field=field):
                source = self.snapshot()
                source[0][field] = value
                row = u.parse_tpex_latest_snapshot(source, self.day)[0]
                self.assertEqual(row, {'code': '3000', 'close': 42.5})
                self.assertFalse(u.stock_only(row))

    def test_verified_full_fallback_can_complete_both_market_close_analysis(self):
        twse = [{'code': str(1000 + i), 'date': '20261210', 'market': 'TWSE',
                 'close': 100, 'pct': 0} for i in range(550)]
        with patch.object(u, 'fetch_twse_daily', return_value=twse), \
             patch.object(u, 'fetch_json_fast', side_effect=[
                 TimeoutError('primary unavailable'), {'aaData': []}, self.snapshot()]):
            rows, day = u.fetch_latest_offhours_close(
                [], datetime(2026, 12, 10, 17, tzinfo=u.TZ), '2026-12-10')
        self.assertEqual(day, '2026-12-10')
        self.assertEqual(sum(r['market'] == 'TPEX' and bool(u.stock_only(r)) for r in rows), 550)

    def test_full_fields_do_not_override_mixed_source_date_rejection(self):
        source = self.snapshot()
        source[-1]['Date'] = '1151209'
        with self.assertRaisesRegex(RuntimeError, 'date mismatch'):
            u.parse_tpex_latest_snapshot(source, self.day)
