"""Audit evidence consumers must select the producer's exact workflow attempt."""
from pathlib import Path
import re
import unittest

WORKFLOW = Path(__file__).resolve().parents[1] / '.github/workflows/jei-colab-audit.yml'


class AuditArtifactAttemptTests(unittest.TestCase):
    def names(self):
        names = re.findall(r'^\s+name: (jei-colab-audit-.*)$', WORKFLOW.read_text(), re.M)
        self.assertEqual(len(names), 2, 'inspect both evidence producer and consumer')
        return names

    def render(self, template, run_id, attempt):
        return template.replace('${{ github.run_id }}', str(run_id)).replace(
            '${{ github.run_attempt }}', str(attempt))

    def test_rerun_evidence_has_a_distinct_identity(self):
        for template in self.names():
            with self.subTest(template=template):
                self.assertNotEqual(self.render(template, 123, 1),
                                    self.render(template, 123, 2))
                self.assertNotEqual(self.render(template, 123, 1),
                                    self.render(template, 124, 1))

    def test_publisher_selects_the_same_attempt_as_uploader(self):
        producer, consumer = self.names()
        for attempt in (1, 2, 10):
            self.assertEqual(self.render(producer, 123, attempt),
                             self.render(consumer, 123, attempt))
