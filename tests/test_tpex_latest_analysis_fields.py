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

    def test_undated_historical_rows_do_not_short_circuit_dated_analysis_fallback(self):
        twse = [{'code': str(1000+i), 'date': '20261210', 'market': 'TWSE',
                 'close': 100, 'pct': 0} for i in range(550)]
        legacy_rows = [[str(3000+i), 'Synthetic stock', '40'] for i in range(550)]
        for metadata in ({}, {'reportDate': None}, {'reportDate': 'unverified'}):
            with self.subTest(metadata=metadata), \
                 patch.object(u, 'fetch_twse_daily', return_value=twse), \
                 patch.object(u, 'fetch_json_fast', side_effect=[
                     TimeoutError('dated source unavailable'),
                     dict(metadata, aaData=legacy_rows), self.snapshot()]) as fetch:
                rows, day = u.fetch_latest_offhours_close(
                    [], datetime(2026,12,10,17,tzinfo=u.TZ), '2026-12-10')
                self.assertEqual(day, '2026-12-10')
                self.assertEqual(fetch.call_count, 3)
                self.assertEqual(sum(r['market']=='TPEX' and bool(u.stock_only(r)) for r in rows), 550)
                self.assertEqual(next(r['close'] for r in rows if r['market']=='TPEX'), 42.5)

    def test_undated_historical_prices_cannot_bypass_wrong_date_latest(self):
        legacy = {'aaData': [[str(3000+i), 'Synthetic stock', '40'] for i in range(550)]}
        latest = self.snapshot()
        for row in latest: row['Date'] = '1151209'
        with patch.object(u, 'fetch_json_fast', side_effect=[
                TimeoutError('dated source unavailable'), legacy, latest]):
            with self.assertRaisesRegex(RuntimeError, 'date mismatch'):
                u.fetch_tpex_daily(self.day)

    def test_exact_dated_historical_prices_remain_usable(self):
        legacy = {'reportDate': '115/12/10',
                  'aaData': [[str(3000+i), 'Synthetic stock', '40'] for i in range(550)]}
        with patch.object(u, 'fetch_json_fast', side_effect=[
                TimeoutError('dated source unavailable'), legacy,
                TimeoutError('latest source unavailable')]) as fetch:
            rows = u.fetch_tpex_daily(self.day)
        self.assertEqual(fetch.call_count, 3)
        self.assertEqual(len(rows), 550)
        self.assertEqual(rows[0]['close'], 40)
        self.assertFalse(u.stock_only(rows[0]))

    def test_exact_dated_history_does_not_suppress_full_latest_analysis(self):
        legacy = {'reportDate': '115/12/10',
                  'aaData': [[str(3000+i), 'Synthetic stock', '40'] for i in range(550)]}
        with patch.object(u, 'fetch_json_fast', side_effect=[
                TimeoutError('dated source unavailable'), legacy, self.snapshot()]) as fetch:
            rows = u.fetch_tpex_daily(self.day)
        self.assertEqual(fetch.call_count, 3)
        self.assertEqual(sum(bool(u.stock_only(row)) for row in rows), 550)
        self.assertEqual(rows[0]['close'], 42.5)

    def test_full_fields_do_not_override_mixed_source_date_rejection(self):
        source = self.snapshot()
        source[-1]['Date'] = '1151209'
        with self.assertRaisesRegex(RuntimeError, 'date mismatch'):
            u.parse_tpex_latest_snapshot(source, self.day)

    def test_conflicting_duplicate_observations_are_rejected_in_either_order(self):
        for field, value in [('Close', '99'), ('Change', '1'),
                             ('TradingShares', '2'), ('CompanyName', 'Other')]:
            source = self.snapshot()
            source.append(dict(source[0], **{field: value}))
            for ordered in (source, source[::-1]):
                with self.subTest(field=field, reversed=ordered is not source):
                    with self.assertRaisesRegex(RuntimeError, 'conflicting duplicate'):
                        u.parse_tpex_latest_snapshot(ordered, self.day)

    def test_identical_normalized_duplicates_preserve_unique_coverage(self):
        source = self.snapshot()
        source.append(dict(source[0], Close='42.50', TradingShares='1,000,000'))
        rows = u.parse_tpex_latest_snapshot(source, self.day)
        self.assertEqual(len(rows), 550)
        self.assertEqual(sum(bool(u.stock_only(r)) for r in rows), 550)
        short = source[:499] + [source[0]] * 100
        with self.assertRaisesRegex(RuntimeError, 'coverage'):
            u.parse_tpex_latest_snapshot(short, self.day)

    def test_conflicting_fallback_cannot_replace_prior_verified_analysis(self):
        source = self.snapshot()
        source.append(dict(source[0], Close='99'))
        previous = [{'date': '2026-12-09', 'market': 'TPEX',
                     'code': '3000', 'close': 40, 'pct': 0}]
        twse = [{'date': '20261210', 'market': 'TWSE',
                 'code': str(1000 + i), 'close': 100, 'pct': 0} for i in range(550)]
        diagnostics = {}
        with patch.object(u, 'fetch_twse_daily', return_value=twse), \
             patch.object(u, 'fetch_json_fast', side_effect=[
                 TimeoutError('dated source unavailable'), {'aaData': []}, source]):
            rows, day = u.fetch_latest_offhours_close(
                previous, datetime(2026, 12, 10, 23, tzinfo=u.TZ),
                '2026-12-09', diagnostics)
        self.assertIsNone(day)
        self.assertEqual(rows, previous)
        self.assertEqual(diagnostics['failures'][0]['market'], 'TPEX')
