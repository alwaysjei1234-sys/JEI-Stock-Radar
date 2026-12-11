"""JSON-only summary replies; model prose remains explicitly unverified."""
import io
import json
import unittest
from unittest.mock import patch
from tools.jei_hybrid_audit import local_summary, run_audit

COUNTS = {'eligible_aggregates': 2, 'underperforming_aggregates': 1}
RAW = json.dumps({'latest_official_day': '2026-11-27', 'groups': {
    'synthetic': {'3': {'completed': 30, 'win_rate_pct': 40,
                          'avg_estimated_net_pct': -1}}}}).encode()


def response(content):
    return io.BytesIO(json.dumps({'model': 'qwen3:4b', 'done': True,
        'done_reason': 'stop', 'message': {'content': content}}).encode())


class StructuredSummaryTests(unittest.TestCase):
    def test_extracts_only_summary_and_attaches_deterministic_research_label(self):
        answer = '2組達樣本門檻，1組未達預設基準。'
        with patch('tools.jei_hybrid_audit.build_opener') as opener:
            opener.return_value.open.return_value = response(json.dumps({'summary': answer}))
            actual = local_summary(COUNTS)
        self.assertEqual(actual, 'AI 未驗證摘要：' + answer + '\n公開觀察統計；不是獨立樣本外回測或實盤績效。')
        body = json.loads(opener.return_value.open.call_args.args[0].data)
        self.assertEqual(body['format']['required'], ['summary'])
        self.assertFalse(body['format']['additionalProperties'])
        self.assertEqual(body['options']['temperature'], 0)

    def test_plain_malformed_extra_fields_and_non_string_answers_fail_closed(self):
        for content in ['plain text', '[]', '{}', '{"summary":null}',
                        '{"summary":true}', '{"summary":42}',
                        '{"summary":" "}', '{"summary":"ok","order":"buy"}',
                        '{"summary":']:
            with self.subTest(content=content), patch('tools.jei_hybrid_audit.build_opener') as opener:
                opener.return_value.open.return_value = response(content)
                with self.assertRaises(ValueError):local_summary(COUNTS)

    def test_bad_structure_retains_existing_deterministic_audit(self):
        baseline = run_audit(RAW)
        with patch('tools.jei_hybrid_audit.build_opener') as opener:
            opener.return_value.open.return_value = response('{"summary":null}')
            result = run_audit(RAW, enabled=True, local_available=True,
                               summarize=local_summary)
        self.assertEqual(result['observed'], baseline['observed'])
        self.assertEqual(result['narrative_status'], 'local_failed_deterministic_audit_retained')
        self.assertEqual(result['routing_candidate'], 'existing_cloud_pipeline')
        self.assertFalse(result['dispatch_performed'])
        self.assertNotIn('narrative', result)
