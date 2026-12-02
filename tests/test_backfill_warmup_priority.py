"""Backfill scheduling keeps warmup completion progressing without new requests."""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from scripts.backfill_twse_ohlcv import select_codes, target_months, run

class WarmupPriorityTests(unittest.TestCase):
    def test_complete_skipped_and_near_ready_first_with_exploration(self):
        asof=date(2026,12,2)
        months=target_months(asof,5)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            codes=["2330","2317","2454","2303","2308","2379"]
            for code,count in zip(codes,[5,4,3,2,0,0]):
                for month in months[:count]:
                    day=asof.isoformat() if month==months[-1] else month[:4]+"-"+month[4:]+"-15"
                    (root/f"{code}-{month}.json").write_text(json.dumps({
                        "code":code,"market":"TWSE","adjusted_for_corporate_actions":False,
                        "ohlcv_units":{"volume":"shares"},"ohlcv":[{"date":day}]}))
            selected=select_codes(codes,months,root,asof,{},4)
            self.assertEqual(selected[:3],["2317","2454","2303"])
            self.assertIn(selected[3],["2308","2379"])
            self.assertNotIn("2330",selected)

    def test_stale_current_month_is_actionable(self):
        asof=date(2026,12,2)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            months=target_months(asof,3)
            for month in months:
                (root/f"2330-{month}.json").write_text(json.dumps({
                  "code":"2330","market":"TWSE","adjusted_for_corporate_actions":False,
                  "ohlcv_units":{"volume":"shares"},"ohlcv":[{"date":"2026-12-01" if month==months[-1] else month[:4]+"-"+month[4:]+"-15"}]}))
            self.assertEqual(select_codes(["2330"],months,root,asof,{},1),["2330"])

    def test_blocked_months_preserved_and_not_selected_if_no_requests(self):
        asof=date(2026,12,2)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            months=target_months(asof,3)
            for month in months:
                (root/f"2330-{month}.json").write_text("invalid cache")
            self.assertEqual(select_codes(["2330","2317"],months,root,asof,{},1),["2317"])
            self.assertTrue(all(p.read_text()=="invalid cache" for p in root.glob("*.json")))

if __name__=="__main__": unittest.main()
