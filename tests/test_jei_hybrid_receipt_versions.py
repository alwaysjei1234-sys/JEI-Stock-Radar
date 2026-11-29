"""An old task receipt cannot masquerade as a newly computed narrative."""
import json
import tempfile
import unittest
from pathlib import Path
from tools.jei_hybrid_worker import atomic_receipt, pull_once
from test_jei_hybrid_worker import data, raw, signal


class ReceiptVersionTests(unittest.TestCase):
    def test_changed_model_result_keeps_distinct_immutable_receipts(self):
        d = data()
        with tempfile.TemporaryDirectory() as td:
            opts = dict(output_dir=Path(td)/'receipts', enable_local=True,
                        reader=lambda:signal(d), fetcher=lambda:raw(d), probe=lambda:True)
            old = pull_once(**opts, job_db=Path(td)/'old.db', summarize=lambda _: '舊版摘要')
            new = pull_once(**opts, job_db=Path(td)/'new.db', summarize=lambda _: '新版摘要')
            self.assertEqual(old['status'], 'receipt_saved')
            self.assertEqual(new['status'], 'receipt_saved')
            self.assertEqual(json.loads(Path(new['receipt']).read_text())['narrative'], '新版摘要')
            self.assertNotEqual(old['receipt'], new['receipt'])
            self.assertEqual(json.loads(Path(old['receipt']).read_text())['narrative'], '舊版摘要')

    def test_zero_observation_guard_does_not_return_legacy_model_receipt(self):
        d = data(0)
        task = signal(d)['task']['task_id']
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)/'receipts'
            old = atomic_receipt(folder, {'task_id':task, 'narrative':'舊版模型判斷',
                                         'narrative_source':'model'})
            result = pull_once(output_dir=folder, job_db=Path(td)/'jobs.db',
                reader=lambda:signal(d), fetcher=lambda:raw(d),
                enable_local=True, probe=lambda:True)
            receipt = json.loads(Path(result['receipt']).read_text())
            self.assertEqual(receipt['narrative_source'], 'deterministic')
            self.assertEqual(receipt['narrative_status'], 'insufficient_observations')
            self.assertNotEqual(Path(result['receipt']), old)
            self.assertEqual(json.loads(old.read_text())['narrative'], '舊版模型判斷')
