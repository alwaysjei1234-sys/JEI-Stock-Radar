"""Successful market publications must wake immutable pick capture safely."""
from pathlib import Path
import unittest


class PickRefreshWorkflowTests(unittest.TestCase):
    def test_direct_official_close_backfill_regrades_only_existing_picks(self):
        workflow = Path('.github/workflows/refresh-pick-validation.yml').read_text()
        push = workflow.split('  push:', 1)[1].split('  pull_request:', 1)[0]
        self.assertIn("'remote/daily_prices.json'", push,
                      'Direct historical price restorations must trigger regrading')
        self.assertIn('  archive_report:', workflow)
        report_job = workflow.split('  archive_report:', 1)[1].split('  refresh:', 1)[0]
        self.assertIn("github.event_name == 'push'", report_job)
        self.assertIn("github.ref == 'refs/heads/main'", report_job)
        self.assertIn('python -m scripts.update_pick_validation --report-only', report_job)
        self.assertIn('sha256sum remote/pick_history.json', report_job)
        self.assertIn('git add -- remote/pick_validation.json', report_job)
        self.assertNotIn('git add remote/pick_history.json', report_job)
        self.assertNotIn('recover_pick_history --ref HEAD --write', report_job)
        # The regular market completion path still creates only same-day
        # authenticated observations; a direct backfill cannot freeze picks.
        refresh = workflow.split('  refresh:', 1)[1]
        self.assertIn("github.event_name != 'push'", refresh)
        self.assertIn('python -m scripts.recover_pick_history --ref HEAD --write', refresh)

    def test_failure_fallback_regrades_without_masking_recovery_failure(self):
        import re
        from types import SimpleNamespace as N
        workflow = Path('.github/workflows/refresh-pick-validation.yml').read_text()
        report_job = workflow.split('  archive_report:', 1)[1].split('  refresh:', 1)[0]
        self.assertIn('needs: refresh', report_job)
        def condition(job, github, result):
            match = re.search(r'^    if: >-\n((?:      .*\n)+)', job, re.M)
            self.assertIsNotNone(match)
            expression = ' '.join(line.strip() for line in match.group(1).splitlines())
            expression = expression.replace('&&', ' and ').replace('||', ' or ')
            return bool(eval(expression, {'__builtins__': {}}, {
                'always': lambda: True, 'github': github,
                'needs': N(refresh=N(result=result))}))
        regular = workflow.split('  refresh:', 1)[1]
        for event, branch, upstream, same_repo, outcome, expected in [
            ('push','main','success',True,'skipped',True),
            ('push','feature','success',True,'skipped',False),
            ('pull_request','main','success',True,'skipped',False),
            ('schedule','main','success',True,'failure',True),
            ('workflow_dispatch','main','success',True,'failure',True),
            ('workflow_run','main','success',True,'failure',True),
            ('workflow_run','main','success',True,'success',False),
            ('workflow_run','feature','success',True,'failure',False),
            ('workflow_run','main','failure',True,'failure',False),
            ('workflow_run','main','success',False,'failure',False),
        ]:
            g=N(event_name=event,ref='refs/heads/'+branch,repository='owner/repo',
                event=N(workflow_run=N(conclusion=upstream,head_branch=branch,
                    head_repository=N(full_name='owner/repo' if same_repo else 'foreign/repo'))))
            # An untrusted or skipped capture cannot supply a failure dependency.
            effective = outcome if condition(regular,g,'unused') else 'skipped'
            with self.subTest(event=event,branch=branch,upstream=upstream,same_repo=same_repo,outcome=outcome):
                self.assertEqual(condition(report_job,g,effective),expected)
        self.assertNotIn('continue-on-error', regular)
        self.assertIn('--report-only', report_job)
        self.assertNotIn('recover_pick_history --ref HEAD --write', report_job)

    def test_backfilled_verified_close_is_graded_without_hindsight_pick_creation(self):
        """Replay the repo's immutable source against its latest dated closes."""
        import json
        from scripts.update_pick_validation import compile_report
        prices = json.loads(Path('remote/daily_prices.json').read_text(encoding='utf-8'))
        ledger = json.loads(Path('remote/pick_history.json').read_text(encoding='utf-8'))
        existing_ids = [p['id'] for p in ledger['picks']]
        archived_days = sorted(day for day, quotes in prices['days'].items()
                               if len(quotes) >= 500)
        self.assertTrue(archived_days)
        latest = archived_days[-1]
        self.assertGreaterEqual(latest, max(p['day'] for p in ledger['picks']))
        report = compile_report(ledger['picks'], prices, latest + ' 20:00')
        self.assertEqual(report['latest_official_day'], latest)
        self.assertEqual([p['id'] for p in report['picks']], existing_ids)
        # A restored price-only session must never manufacture stock picks.
        if latest not in {p['day'] for p in ledger['picks']}:
            self.assertFalse(any(p['day'] == latest for p in report['picks']))

    def test_capture_has_market_completion_trigger_and_main_only_writer(self):
        workflow = Path('.github/workflows/refresh-pick-validation.yml').read_text()
        self.assertIn('workflow_run:', workflow)
        self.assertIn('"Update JEI Market Feed"', workflow)
        self.assertIn('"JEI Stalled Market Feed Recovery"', workflow)
        self.assertIn('types: [completed]', workflow)
        writer = workflow.split('  refresh:', 1)[1]
        self.assertIn("github.event_name != 'pull_request'", writer)
        self.assertIn("github.event.workflow_run.conclusion == 'success'", writer)
        self.assertIn("github.event.workflow_run.head_branch == 'main'", writer)
        self.assertIn('github.event.workflow_run.head_repository.full_name == github.repository', writer)
        self.assertIn('ref: main', writer)
        recovery = writer.index('python -m scripts.recover_pick_history --ref HEAD --write')
        update = writer.index('python -m scripts.update_pick_validation')
        publish = writer.index('git add remote/pick_validation.json remote/pick_history.json')
        self.assertLess(recovery, update)
        self.assertLess(update, publish)
        self.assertNotIn('--report-only', writer)
        self.assertIn("if: github.event_name == 'pull_request'", workflow)


if __name__ == '__main__':
    unittest.main()
