"""Boolean candidate values are not prices or frozen strategy scores."""
import copy
from datetime import datetime
import unittest

from scripts.update_pick_validation import GROUPS, TZ, freeze_picks, update
from test_pick_validation import DATES, archive, feed


class PickCandidateNumericTypesTests(unittest.TestCase):
    def test_boolean_scores_are_rejected_without_reordering_other_candidates(self):
        for value in (True, False):
            with self.subTest(value=value):
                source = feed()
                source['attack'] = copy.deepcopy(source['attack'])
                source['attack'][0]['score'] = value
                original = copy.deepcopy(source)
                rows = freeze_picks(source, archive(1)['days'][DATES[0]], DATES[0])
                attack = [r for r in rows if r['group'] == 'attack']
                self.assertEqual([(r['code'], r['rank']) for r in attack], [('2603', 2)])
                self.assertEqual(source, original)

    def test_true_is_not_a_one_dollar_displayed_candidate_price(self):
        source, prices = feed(), archive(1)
        prices['days'][DATES[0]]['2344'] = 1
        source['attack'] = copy.deepcopy(source['attack'])
        source['attack'][0]['price'] = True
        rows = freeze_picks(source, prices['days'][DATES[0]], DATES[0])
        self.assertFalse(any(r['group'] == 'attack' and r['code'] == '2344' for r in rows))

    def test_all_boolean_scores_cannot_be_sealed_as_picks_or_an_empty_session(self):
        source, prices = feed(), archive(1)
        for group in GROUPS:
            source[group] = [{'code': '2344', 'price': 100, 'score': True}]
        prior = {'schema': 1, 'picks': []}
        original = copy.deepcopy(source)
        with self.assertRaisesRegex(ValueError, '沒有可封存'):
            update(source, prices, prior, datetime(2026, 10, 13, 16, tzinfo=TZ))
        self.assertEqual(prior, {'schema': 1, 'picks': []})
        self.assertEqual(source, original)

    def test_existing_numeric_and_numeric_string_inputs_remain_supported(self):
        for price, score in ((100, 95), (100.0, 95.5), ('100', '95.5'), (100, 0)):
            with self.subTest(price=price, score=score):
                source = feed()
                source['attack'] = [{'code': '2344', 'price': price, 'score': score}]
                rows = freeze_picks(source, archive(1)['days'][DATES[0]], DATES[0])
                attack = [r for r in rows if r['group'] == 'attack']
                self.assertEqual(len(attack), 1)
                self.assertEqual(attack[0]['score'], float(score))
                self.assertEqual(attack[0]['signal_close'], 100)
