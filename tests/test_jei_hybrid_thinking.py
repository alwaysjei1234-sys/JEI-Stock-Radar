"""Reproduce the Qwen3 thinking-only reply observed in the cloud CPU pilot."""
import io
import json
import unittest
from unittest.mock import patch
from tools.jei_hybrid_audit import local_summary, run_audit


class ThinkingBudgetTests(unittest.TestCase):
    def test_summary_disables_thinking_to_reserve_answer_budget(self):
        response = io.BytesIO(json.dumps({
            'model': 'qwen3:4b', 'done': True,
            'message': {'content': json.dumps({'summary': '這是公開觀察統計，並非獨立樣本外回測。'})}
        }).encode())
        with patch('tools.jei_hybrid_audit.build_opener') as opener:
            opener.return_value.open.return_value = response
            answer = local_summary({'eligible_aggregates': 10,
                                    'underperforming_aggregates': 10})
        request = opener.return_value.open.call_args.args[0]
        body = json.loads(request.data)
        self.assertIs(body.get('think'), False)
        self.assertEqual(body['options']['num_predict'], 160)
        self.assertTrue(body['messages'][1]['content'].endswith('\n/no_think'))
        self.assertEqual(json.loads(body['messages'][1]['content'].removesuffix('\n/no_think')), {
            'eligible_aggregates': 10, 'underperforming_aggregates': 10})
        self.assertIn('公開觀察統計', answer)

    def test_thinking_only_reply_still_retains_deterministic_fallback(self):
        raw = json.dumps({'latest_official_day': '2026-11-27', 'groups': {
            'synthetic': {'3': {'completed': 30, 'win_rate_pct': 40,
                                 'avg_estimated_net_pct': -1}}}}).encode()
        response = io.BytesIO(json.dumps({
            'model': 'qwen3:4b', 'done': True, 'done_reason': 'length',
            'message': {'content': '', 'thinking': 'Synthetic reasoning only'}
        }).encode())
        with patch('tools.jei_hybrid_audit.build_opener') as opener:
            opener.return_value.open.return_value = response
            result = run_audit(raw, enabled=True, local_available=True,
                               summarize=local_summary)
        self.assertEqual(result['observed'], run_audit(raw)['observed'])
        self.assertEqual(result['routing_candidate'], 'existing_cloud_pipeline')
        self.assertEqual(result['narrative_status'],
                         'local_failed_deterministic_audit_retained')
        self.assertNotIn('narrative', result)
        self.assertFalse(result['dispatch_performed'])

    def test_truncated_visible_answer_is_rejected(self):
        response = io.BytesIO(json.dumps({
            'model': 'qwen3:4b', 'done': True, 'done_reason': 'length',
            'message': {'content': '這是一段尚未完成的摘要'}
        }).encode())
        with patch('tools.jei_hybrid_audit.build_opener') as opener:
            opener.return_value.open.return_value = response
            with self.assertRaises(ValueError):
                local_summary({'eligible_aggregates': 10,
                               'underperforming_aggregates': 10})
