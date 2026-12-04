"""Conflicting live/read-only gates cannot authorize immutable close capture."""
import copy
from datetime import datetime
import unittest

from scripts.update_pick_validation import TZ, close_verified, update
from scripts.recover_pick_history import recover
from test_pick_validation import archive, feed, DATES


class PickCloseMetadataGuardTests(unittest.TestCase):
    def test_explicit_non_false_gates_cannot_freeze_or_seal_a_session(self):
        prices = archive(1)
        now = datetime(2026, 10, 13, 16, tzinfo=TZ)
        prior = {'schema': 1, 'picks': []}
        for field in ('live_valid', 'historical_readonly', 'no_new_picks'):
            for value in (True, None, 0, 1, 'false', [], {}):
                with self.subTest(field=field, value=value):
                    source = feed()
                    source['market'][field] = value
                    original = copy.deepcopy(source)
                    ledger, report, captured = update(source, prices, prior, now)
                    self.assertFalse(captured, 'Conflicting status authorized immutable picks')
                    self.assertEqual(ledger['picks'], [])
                    self.assertFalse(ledger.get('empty_sessions'))
                    self.assertEqual(source, original)
                    self.assertEqual(prior, {'schema': 1, 'picks': []})

    def test_explicit_false_and_legacy_omitted_flags_keep_valid_capture(self):
        for explicit in (False, True):
            source = feed()
            if explicit:
                source['market'].update(live_valid=False, historical_readonly=False, no_new_picks=False)
            self.assertTrue(close_verified(source, archive(1), DATES[0]))
            ledger, _, captured = update(source, archive(1), {'schema': 1, 'picks': []},
                                         datetime(2026, 10, 13, 16, tzinfo=TZ))
            self.assertTrue(captured)
            self.assertEqual(len(ledger['picks']), 10)

    def test_readonly_empty_groups_do_not_masquerade_as_verified_no_signal_day(self):
        source = feed()
        source['market']['no_new_picks'] = True
        for group in ('attack', 'next', 'monster', 'tomorrow_monster', 'future_monster'):
            source[group] = []
        ledger, _, captured = update(source, archive(1), {'schema': 1, 'picks': []},
                                     datetime(2026, 10, 13, 16, tzinfo=TZ))
        self.assertFalse(captured)
        self.assertFalse(ledger.get('empty_sessions'))

    def test_recovery_does_not_import_contradictory_contemporaneous_blob(self):
        from test_pick_history_recovery import RecoveryTests
        for flag in ('live_valid', 'historical_readonly', 'no_new_picks'):
            prior, prices, sources, now = RecoveryTests().fixture()
            original = copy.deepcopy(prior)
            sources[0]['feed']['market'][flag] = True
            with self.subTest(flag=flag), self.assertRaisesRegex(ValueError, 'No contemporaneous'):
                recover(prior, prices, sources, now)
            self.assertEqual(prior, original)

