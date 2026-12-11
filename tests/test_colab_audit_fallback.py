"""Exercise the audit workflow's actual completion and publication predicates."""
from pathlib import Path
import re
import unittest

WORKFLOW=Path('.github/workflows/jei-colab-audit.yml')
SOURCE='JEI Daily Brief and Optional LINE'
REPO='alwaysjei1234-sys/JEI-Stock-Radar'

class ColabAuditFallbackTests(unittest.TestCase):
    def workflow(self): return WORKFLOW.read_text()

    def allowed(self, job='audit', **changes):
        text=self.workflow().split('  '+job+':\n',1)[1]
        text=re.split(r'^  [a-z_]+:\n',text,maxsplit=1,flags=re.M)[0]
        match=re.search(r'^    if: >-\n((?:      .*\n)+)',text,re.M)
        if not match:return True
        expression=' '.join(x.strip() for x in match.group(1).splitlines())
        context={'github.event_name':'workflow_run','github.ref':'refs/heads/main',
            'github.repository':REPO,'github.event.workflow_run.name':SOURCE,
            'github.event.workflow_run.event':'schedule',
            'github.event.workflow_run.conclusion':'success',
            'github.event.workflow_run.head_branch':'main',
            'github.event.workflow_run.head_repository.full_name':REPO,
            'needs.audit.outputs.coordination_ready':'true'}
        context.update(changes)
        for key in sorted(context,key=len,reverse=True):
            expression=expression.replace(key,repr(context[key]))
        expression=expression.replace('always()','True').replace('!cancelled()','True')
        expression=expression.replace('&&',' and ').replace('||',' or ')
        return bool(eval(expression,{'__builtins__':{}},{}))

    def test_independent_scheduled_brief_completion_is_subscribed(self):
        # 48780921433 is the latest observed scheduled audit, while later
        # scheduled brief 48828158264 succeeded without waking this audit.
        text=self.workflow()
        self.assertIn('  workflow_run:',text)
        callback=text.split('  workflow_run:',1)[1].split('permissions:',1)[0]
        self.assertIn('- '+SOURCE,callback)
        self.assertIn('types: [completed]',callback)
        self.assertIn("cron: '37 * * * *'",text)

    def test_trusted_completion_can_compute_and_publish_current_task(self):
        self.assertTrue(self.allowed())
        self.assertTrue(self.allowed('publish_coordination'),
                        'Fallback evidence must not remain only in an artifact')

    def test_untrusted_or_chained_completions_cannot_compute_or_publish(self):
        for change in [
            {'github.event.workflow_run.event':event} for event in
            ('workflow_run','push','pull_request','workflow_dispatch')
        ]+[
            {'github.event.workflow_run.name':'Unrelated workflow'},
            {'github.event.workflow_run.conclusion':'failure'},
            {'github.event.workflow_run.conclusion':'cancelled'},
            {'github.event.workflow_run.head_branch':'feature'},
            {'github.event.workflow_run.head_repository.full_name':'foreign/repo'},
            {'github.ref':'refs/heads/feature'},
        ]:
            with self.subTest(change=change):
                # Missing workflow_run guards used to admit arbitrary events.
                compute=self.allowed(**change)
                self.assertFalse(compute)
                self.assertFalse(self.allowed('publish_coordination',**change))

    def test_original_entry_points_and_publication_guards_remain(self):
        for event in ('push','pull_request','schedule','workflow_dispatch'):
            self.assertTrue(self.allowed(**{'github.event_name':event}))
        self.assertFalse(self.allowed('publish_coordination',**{
            'needs.audit.outputs.coordination_ready':'false'}))
        self.assertFalse(self.allowed('publish_coordination',**{
            'github.event_name':'pull_request'}))
        self.assertFalse(self.allowed('publish_coordination',**{
            'github.event_name':'push','github.ref':'refs/heads/feature'}))

    def test_changes_get_ci_and_preserve_main_checkout_boundary(self):
        text=self.workflow()
        self.assertIn("'tests/test_colab_audit_fallback.py'",text)
        self.assertIn("test_colab_audit_fallback.py' -v",text)
        # Never checkout or execute an upstream artifact/branch under secrets.
        audit=text.split('  audit:\n',1)[1].split('  optional_colab_review:',1)[0]
        self.assertNotIn('workflow_run.head_sha',audit)
        self.assertNotIn('workflow_run.head_branch',audit.split('steps:',1)[1])
        self.assertNotIn('actions/download-artifact',audit)

    def test_audit_callback_chain_never_authorizes_line(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from scripts.brief_dispatch_policy import select_policy
        for hour in (9,19):
            now=datetime(2026,12,11,hour,10,tzinfo=ZoneInfo('Asia/Taipei'))
            self.assertFalse(select_policy('workflow_run','','close','false','',now,
                workflow_name='JEI Compute Provenance Audit (GitHub Actions)',
                workflow_event='workflow_run',workflow_conclusion='success',
                workflow_branch='main')[1])
