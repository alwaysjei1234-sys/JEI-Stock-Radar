"""A reconnect must verify an existing receipt before reporting success."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from tools.jei_colab_coordination import task_from_picks
from tools.jei_hybrid_worker import MAX_BYTES, pull_once


class ReceiptIntegrityTests(unittest.TestCase):
    def test_reconnect_rejects_corrupt_receipt_without_overwriting_or_reinference(self):
        data = {"latest_official_day": "2026-11-26", "groups": {"attack": {"3": {
            "completed": 40, "win_rate_pct": 25, "avg_estimated_net_pct": -2.5}}}}
        raw = json.dumps(data).encode()
        task = task_from_picks(data, versioned=True)
        for corruption in ("truncated", "wrong_content", "non_object", "oversized"):
            with self.subTest(corruption=corruption), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                summarize = Mock(return_value="公開合成摘要")
                options = dict(output_dir=root / "receipts", job_db=root / "jobs.db",
                    enable_local=True, reader=lambda: {"task": task},
                    fetcher=lambda: raw, probe=lambda: True, summarize=summarize)
                first = pull_once(**options)
                self.assertEqual(first["status"], "receipt_saved")
                receipt = Path(first["receipt"])
                document = json.loads(receipt.read_text())
                if corruption == "truncated":
                    damaged = b'{"task_id":'
                elif corruption == "wrong_content":
                    document["observed"]["eligible_aggregates"] = 999
                    damaged = json.dumps(document).encode()
                elif corruption == "non_object":
                    damaged = b"[]"
                else:
                    damaged = b" " * (MAX_BYTES + 1)
                receipt.write_bytes(damaged)
                second = pull_once(**options)
                self.assertEqual(second["status"], "retry_later")
                self.assertEqual(second["error_stage"], "receipt_write")
                self.assertFalse(second["uploaded"])
                self.assertEqual(receipt.read_bytes(), damaged)
                self.assertEqual(summarize.call_count, 1)
                self.assertFalse(list(receipt.parent.glob(".receipt-*.tmp")))

    def test_verified_cache_reconnect_preserves_first_receipt_bytes(self):
        data = {"latest_official_day": "2026-11-26", "groups": {"attack": {"3": {
            "completed": 40, "win_rate_pct": 25, "avg_estimated_net_pct": -2.5}}}}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            summarize = Mock(return_value="公開合成摘要")
            options = dict(output_dir=root / "receipts", job_db=root / "jobs.db",
                enable_local=True, reader=lambda: {"task": task_from_picks(data, versioned=True)},
                fetcher=lambda: json.dumps(data).encode(), probe=lambda: True,
                summarize=summarize)
            first = pull_once(**options)
            receipt = Path(first["receipt"])
            original = receipt.read_bytes()
            data["updated_at"] = "publication metadata changed"
            second = pull_once(**options)
            self.assertEqual(second["status"], "receipt_saved")
            self.assertEqual(second["receipt"], str(receipt))
            self.assertEqual(second["narrative_source"], "cache")
            self.assertEqual(receipt.read_bytes(), original)
            self.assertEqual(summarize.call_count, 1)
