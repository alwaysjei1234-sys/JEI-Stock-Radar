"""No mature aggregates means insufficient evidence, never a model judgment."""
import json
import unittest
from unittest.mock import Mock
from tools.jei_hybrid_audit import run_audit


def raw(groups):
    return json.dumps({'latest_official_day': '2026-11-27', 'groups': groups}).encode()


class EmptyObservationTests(unittest.TestCase):
    def test_no_eligible_aggregates_never_calls_model_or_labels_performance(self):
        cases = [{}, {'synthetic': {'3': {'completed': 0, 'win_rate_pct': None,
                                         'avg_estimated_net_pct': None}}},
                 {'synthetic': {'3': {'completed': 29, 'win_rate_pct': 80,
                                         'avg_estimated_net_pct': 2}}}]
        for groups in cases:
            with self.subTest(groups=groups):
                summary = Mock(return_value='unverified model judgment')
                data = raw(groups)
                result = run_audit(data, enabled=True, local_available=True,
                                   summarize=summary)
                summary.assert_not_called()
                self.assertEqual(result['observed'], run_audit(data)['observed'])
                self.assertEqual(result['narrative_status'], 'insufficient_observations')
                self.assertEqual(result['narrative_source'], 'deterministic')
                self.assertIn('不足以判定策略好壞', result['narrative'])
                self.assertIn('非獨立樣本外', result['narrative'])
                self.assertFalse(result['dispatch_performed'])

    def test_zero_eligible_bypasses_cached_model_summary_as_well(self):
        store = Mock()
        store.summarize_once.return_value = ('old model narrative', 'cache')
        summary = Mock()
        result = run_audit(raw({}), enabled=True, local_available=True,
                           summarize=summary, job_store=store)
        summary.assert_not_called()
        store.summarize_once.assert_not_called()
        self.assertEqual(result['narrative_source'], 'deterministic')
        self.assertFalse(result['dispatch_performed'])

    def test_disabled_pilot_keeps_existing_no_narrative_contract(self):
        summary = Mock()
        result = run_audit(raw({}), local_available=True, summarize=summary)
        summary.assert_not_called()
        self.assertEqual(result['narrative_status'], 'not_requested')
        self.assertIsNone(result['narrative_source'])
        self.assertNotIn('narrative', result)

    def test_eligible_aggregate_still_uses_optional_model(self):
        summary = Mock(return_value='synthetic research summary')
        result = run_audit(raw({'synthetic': {'3': {'completed': 30,
            'win_rate_pct': 40, 'avg_estimated_net_pct': -1}}}),
            enabled=True, local_available=True, summarize=summary)
        summary.assert_called_once()
        self.assertEqual(result['observed']['eligible_aggregates'], 1)
        self.assertEqual(result['narrative_source'], 'model')
        self.assertFalse(result['dispatch_performed'])
