"""Impossible archive calendar keys must not abort valid frozen outcomes."""
import copy
import unittest
from scripts.update_pick_validation import compile_report
from test_pick_horizon_closures import fixture


class PickInvalidCalendarTests(unittest.TestCase):
    def test_impossible_archive_dates_cannot_abort_or_change_valid_outcomes(self):
        picks, archive = fixture(['2026-11-19', '2026-11-20', '2026-11-23', '2026-11-24'])
        expected = compile_report(picks, archive, '2026-11-24 16:00')
        for day in ('2026-11-31', '2026-13-01', '2026-00-01', '2026-02-29'):
            with self.subTest(day=day):
                corrupted = copy.deepcopy(archive)
                corrupted['days'][day] = {str(1000+i): 9999.0 for i in range(600)}
                before = copy.deepcopy((picks, corrupted))
                self.assertEqual(compile_report(picks, corrupted, '2026-11-24 16:00'), expected)
                self.assertEqual((picks, corrupted), before)

    def test_valid_leap_day_is_preserved_as_an_official_observation(self):
        picks, archive = fixture(['2024-02-28', '2024-02-29', '2024-03-01', '2024-03-04'])
        outcome = compile_report(picks, archive, '2024-03-04 16:00')['picks'][0]['outcomes'][0]
        self.assertEqual(outcome['status'], 'complete')
        self.assertEqual(outcome['end_day'], '2024-03-04')
        self.assertEqual(outcome['observed_closes'], 3)
