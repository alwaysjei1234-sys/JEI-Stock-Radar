"""Off-hours source failures must not publish arbitrary response text."""
import contextlib
import io
import json
import unittest
from datetime import datetime
from unittest.mock import patch
from scripts import update_system as u

class OffhoursPublicLogTests(unittest.TestCase):
    def test_source_exception_text_is_not_written_to_public_logs(self):
        errors = [TimeoutError("SYNTHETIC_PRIVATE_TOKEN"),
                  RuntimeError("SYNTHETIC_PRIVATE_TOKEN")]
        for error in errors:
            with self.subTest(error=type(error).__name__):
                output = io.StringIO()
                diagnostic = {}
                with patch.object(u, "fetch_twse_daily", side_effect=error), contextlib.redirect_stdout(output):
                    rows, day = u.fetch_latest_offhours_close(
                        [], datetime(2026, 11, 6, 16, tzinfo=u.TZ),
                        "2026-11-06", diagnostic)
                self.assertEqual((rows, day), ([], None))
                self.assertNotIn("SYNTHETIC_PRIVATE_TOKEN", output.getvalue())
                logged = json.loads(output.getvalue())
                self.assertEqual(logged["market"], "TWSE")
                self.assertEqual(logged["error_type"], type(error).__name__)
                self.assertEqual(logged["code"], diagnostic["failures"][0]["code"])
                self.assertEqual(logged["offhours_close_error"], "2026-11-06")

    def test_failure_is_redacted_even_without_optional_diagnostics(self):
        output = io.StringIO()
        with patch.object(u, "fetch_twse_daily", side_effect=ValueError("SYNTHETIC_PRIVATE_TOKEN")), contextlib.redirect_stdout(output):
            u.fetch_latest_offhours_close(
                [], datetime(2026, 11, 6, 16, tzinfo=u.TZ), "2026-11-06")
        self.assertNotIn("SYNTHETIC_PRIVATE_TOKEN", output.getvalue())
        self.assertEqual(json.loads(output.getvalue())["code"], "source_unavailable_or_unverified")
