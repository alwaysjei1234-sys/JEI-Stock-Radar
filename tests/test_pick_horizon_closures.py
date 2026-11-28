"""Corrupted high-coverage closure rows cannot shorten fixed trading horizons."""
import copy
import unittest
from scripts.update_pick_validation import compile_report


def fixture(days):
    archive = {'schema': 1, 'kind': 'official_daily_close', 'days': {
        day: {str(1000+i): 100.0 for i in range(600)} for day in days}}
    frozen = [{'id': days[0]+':attack:1000', 'day': days[0], 'group': 'attack',
               'rank': 1, 'code': '1000', 'name': 'synthetic', 'score': 90,
               'signal_close': 100.0, 'origin': 'synthetic'}]
    return frozen, archive


class PickHorizonClosureTests(unittest.TestCase):
    def test_weekend_prices_do_not_complete_three_days_early(self):
        picks, archive = fixture(['2026-11-19', '2026-11-20', '2026-11-23', '2026-11-24'])
        expected = compile_report(picks, archive, '2026-11-24 16:00')
        original = copy.deepcopy(picks)
        archive['days']['2026-11-21'] = {str(1000+i): 9999.0 for i in range(600)}
        actual = compile_report(picks, archive, '2026-11-24 16:00')
        self.assertEqual(actual['picks'][0]['outcomes'][0]['end_day'], '2026-11-24')
        self.assertEqual(actual, expected)
        self.assertEqual(picks, original)

    def test_known_scheduled_and_unscheduled_closures_cannot_change_returns(self):
        picks, archive = fixture(['2026-10-22', '2026-10-27', '2026-10-28', '2026-10-29'])
        expected = compile_report(picks, archive, '2026-10-29 16:00')
        for closed in ('2026-10-23', '2026-10-24', '2026-10-25', '2026-10-26'):
            with self.subTest(closed=closed):
                polluted = copy.deepcopy(archive)
                polluted['days'][closed] = {str(1000+i): 9999.0 for i in range(600)}
                self.assertEqual(compile_report(picks, polluted, '2026-10-29 16:00'), expected)

    def test_closed_archive_tail_is_not_latest_official_day_or_new_cohort(self):
        picks, archive = fixture(['2026-11-19', '2026-11-20'])
        expected = compile_report(picks, archive, '2026-11-22 16:00')
        archive['days']['2026-11-21'] = {str(1000+i): 9999.0 for i in range(600)}
        extra = {**picks[0], 'id': 'closed', 'day': '2026-11-21', 'signal_close': 9999.0}
        actual = compile_report(picks+[extra], archive, '2026-11-22 16:00')
        self.assertEqual(actual['latest_official_day'], '2026-11-20')
        # The immutable ledger's raw count remains auditable; only eligible
        # observations and their outcomes exclude the bad closed-day cohort.
        self.assertEqual(actual['total_frozen_picks'], 2)
        expected['total_frozen_picks'] = 2
        self.assertEqual(actual, expected)
