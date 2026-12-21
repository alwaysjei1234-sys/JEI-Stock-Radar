"""A slow MIS scan must stop launching new requests within this refresh.

The monotonic clock models latency; no real network or wall-clock sleeps.
"""
import copy
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from unittest.mock import patch

from scripts import update_system as u


class Clock:
    def __init__(self):
        self.value = 0
        self.lock = threading.Lock()
        self.starts = []

    def now(self):
        with self.lock:
            return self.value

    def request(self, channels, duration):
        with self.lock:
            self.starts.append((self.value, tuple(channels)))
            self.value += duration


class MisScanBudgetTests(unittest.TestCase):
    moment = datetime(2026, 11, 5, 10, 0, tzinfo=u.TZ)

    def rows(self, count=2000):
        return [dict(code=str(1000 + i), market='TWSE', close=100) for i in range(count)]

    def quotes(self, channels):
        return [dict(c=channel[4:-3], ex='tse', ch=channel[4:], d='20261105',
                     t='09:59:00', z='101', y='100', v='1') for channel in channels]

    def run_scan(self, clock, fetch, rows=None):
        # Serialize synthetic time advances, while still using a real worker
        # pool/futures. Production may finish two already-admitted requests.
        with patch.object(u.time, 'monotonic', clock.now), \
             patch.object(u.time, 'sleep'), \
             patch.object(u, 'ThreadPoolExecutor', side_effect=lambda **kw: ThreadPoolExecutor(max_workers=1)), \
             patch.object(u, 'mis_service_probe', return_value=(True, 1, None)), \
             patch.object(u, 'fetch_mis_channels', side_effect=fetch), \
             patch.object(u, 'MIS_SCAN_BUDGET_SECONDS', 120, create=True):
            return u.enrich_live(self.rows() if rows is None else rows, self.moment)

    def test_slow_bulk_scan_stops_new_batches_retries_and_index(self):
        clock = Clock()
        def fetch(channels):
            clock.request(channels, 70)
            return self.quotes(channels)
        rows, count, index, errors, stats = self.run_scan(clock, fetch)
        self.assertTrue(all(start < 120 for start, _ in clock.starts),
                        'MIS launched more requests after whole-scan budget expired')
        self.assertLessEqual(len(clock.starts), 3)  # two already-running workers may finish
        self.assertGreater(count, 0)
        self.assertLess(count, len(rows))
        self.assertIsNone(index)
        self.assertTrue(stats['scan_budget_exhausted'])
        self.assertEqual(stats['index_request_attempts'], 0)
        self.assertEqual(stats['index_quote_status'], 'scan_budget_exhausted')
        self.assertEqual(stats['retry_requested'], 0)
        self.assertTrue(any('budget' in error for error in errors))
        self.assertEqual(sum(row.get('live') is True for row in rows), count)

    def test_nine_second_batches_reserve_one_gated_index_attempt(self):
        clock = Clock()
        def fetch(channels):
            clock.request(channels, 9)
            if channels == ['tse_t00.tw']:
                return [dict(c='t00', ex='tse', ch='t00.tw', d='20261105',
                             t='09:59:00', z='40400', y='40000')]
            return self.quotes(channels)
        rows, count, index, _, stats = self.run_scan(clock, fetch)
        self.assertGreater(count, 0)
        self.assertLess(count, len(rows))
        self.assertEqual(clock.starts[-1][1], ('tse_t00.tw',))
        self.assertEqual(index, 1)
        self.assertEqual(stats['index_request_attempts'], 1)
        self.assertEqual(stats['index_quote_status'], 'verified')

    def test_expired_failed_batch_does_not_start_split_requests(self):
        clock = Clock()
        def fetch(channels):
            clock.request(channels, 130)
            raise TimeoutError('synthetic transport timeout')
        original = self.rows(100)
        rows, count, index, _, stats = self.run_scan(clock, fetch, copy.deepcopy(original))
        self.assertTrue(all(start < 120 for start, _ in clock.starts),
                        'expired failed MIS batch still started split retries')
        self.assertLessEqual(len(clock.starts), 2)
        self.assertEqual((count, index), (0, None))
        self.assertEqual(rows, original)
        self.assertTrue(stats['scan_budget_exhausted'])

    def test_fast_scan_retains_normal_quotes_and_index_validation(self):
        clock = Clock()
        def fetch(channels):
            clock.request(channels, 1)
            if channels == ['tse_t00.tw']:
                return [dict(c='t00', ex='tse', ch='t00.tw', d='20261105',
                             t='09:59:00', z='40400', y='40000')]
            return self.quotes(channels)
        rows, count, index, _, stats = self.run_scan(clock, fetch, self.rows(50))
        self.assertEqual(count, 50)
        self.assertEqual(index, 1)
        self.assertEqual(stats['index_quote_status'], 'verified')
        self.assertFalse(stats['scan_budget_exhausted'])
        self.assertEqual(stats['index_request_attempts'], 1)
        self.assertTrue(all(row.get('live') is True for row in rows))
