"""Audit wrapper contract tests for guarded extension steps."""
import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import session_guard


class GuardedStepTests(unittest.TestCase):
    def test_records_serialized_details_page_url_and_purpose(self):
        details={"page_url":"https://app.test/path","target":"button","count":2}
        with patch.object(session_guard,"append_step") as append:
            session_guard.record_guarded_step("fixture","custom_action",details,purpose="verify a local control")
        append.assert_called_once_with("fixture","main","custom_action",
            '{"page_url": "https://app.test/path", "target": "button", "count": 2}',
            "https://app.test/path",purpose="verify a local control")

    def test_recording_failure_is_reported_without_raising(self):
        stderr=io.StringIO()
        with patch.object(session_guard,"append_step",side_effect=OSError("fixture")), contextlib.redirect_stderr(stderr):
            session_guard.record_guarded_step("fixture","custom_action",{},purpose="p")
        self.assertIn("Could not record audit step: fixture",stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
