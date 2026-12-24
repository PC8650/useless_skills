"""Driver JSON error mode is opt-in and leaves successful legacy output intact."""
import contextlib
import io
import json
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[1] / "scripts"))
import driver


class DriverJsonErrorTests(unittest.TestCase):
    def test_wiki_review_child_failure_propagates_exit_code(self):
        import subprocess
        argv=["driver.py","wiki","--session","fixture","--wiki-cmd","review","--wiki-terms","form","--json-errors"]
        result=subprocess.CompletedProcess(["wiki.py"],5,"", "failure details")
        with patch.object(sys,"argv",argv), patch("subprocess.run",return_value=result):
            with self.assertRaises(SystemExit) as raised: driver.main()
        self.assertEqual(raised.exception.code,5)

    def test_argument_errors_emit_json_and_nonzero_exit(self):
        stderr=io.StringIO()
        argv=["driver.py","wiki","--json-errors","--not-a-real-option"]
        with patch.object(sys,"argv",argv), contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as raised:
                driver.main()
        self.assertEqual(raised.exception.code,2)
        payload=json.loads(stderr.getvalue())
        self.assertEqual(payload["phase"],"parse")
        self.assertEqual(payload["error"],"invalid_arguments")

    def test_runtime_errors_emit_sanitized_json_and_nonzero_exit(self):
        stderr=io.StringIO()
        argv=["driver.py","wiki","--session","fixture","--wiki-cmd","review","--wiki-terms","x","--json-errors"]
        with patch.object(sys,"argv",argv), patch.object(driver,"_main_impl",side_effect=RuntimeError("https://outside.test/?token=abc")), contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as raised:
                driver.main()
        self.assertEqual(raised.exception.code,1)
        payload=json.loads(stderr.getvalue())
        self.assertEqual(payload["error"],"driver_failure")
        self.assertNotIn("outside.test",stderr.getvalue())

    def test_proto_child_failure_is_wrapped_and_exit_code_propagates(self):
        import subprocess
        stderr=io.StringIO(); stdout=io.StringIO()
        argv=["driver.py","proto","--session","fixture","--proto-cmd","scan","--json-errors"]
        result=subprocess.CompletedProcess(["proto.py"],3,"", "ERROR: fixture failure")
        from contextlib import ExitStack
        with ExitStack() as stack:
            stack.enter_context(patch.object(sys,"argv",argv))
            stack.enter_context(patch("subprocess.run",return_value=result))
            stack.enter_context(contextlib.redirect_stderr(stderr))
            stack.enter_context(contextlib.redirect_stdout(stdout))
            with self.assertRaises(SystemExit) as raised: driver.main()
        self.assertEqual(raised.exception.code,3)
        payload=json.loads(stderr.getvalue())
        self.assertEqual(payload["phase"],"child_process")
        self.assertEqual(payload["target"],{"kind":"command","command":"scan"})
        self.assertTrue(stderr.getvalue().endswith("\n"))
        self.assertNotIn("\n",stderr.getvalue().rstrip("\n"))

    def test_proto_child_valid_envelope_is_checked_and_resanitized(self):
        import subprocess
        stderr=io.StringIO()
        argv=["driver.py","proto","--session","fixture","--proto-cmd","scan","--json-errors"]
        valid='{"error":"child_failed","phase":"child_process","target":{"kind":"command","command":"scan"},"hint":"safe","detail":"https://outside.test/path token=abc"}'
        result=subprocess.CompletedProcess(["proto.py"],4,"",valid)
        with patch.object(sys,"argv",argv), patch("subprocess.run",return_value=result), contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as raised: driver.main()
        self.assertEqual(raised.exception.code,4)
        payload=json.loads(stderr.getvalue())
        self.assertNotIn("outside.test",json.dumps(payload)); self.assertNotIn("abc",json.dumps(payload))

    def test_proto_child_success_stdout_is_unchanged_in_json_error_mode(self):
        import subprocess
        stdout=io.StringIO()
        argv=["driver.py","proto","--session","fixture","--proto-cmd","status","--json-errors"]
        result=subprocess.CompletedProcess(["proto.py"],0,"PROTO STATUS OK\n","")
        with patch.object(sys,"argv",argv), patch("subprocess.run",return_value=result), contextlib.redirect_stdout(stdout):
            self.assertIsNone(driver.main())
        self.assertEqual(stdout.getvalue(),"PROTO STATUS OK\n")

    def test_legacy_runtime_error_remains_plain_text(self):
        stderr=io.StringIO()
        with patch.object(sys,"argv",["driver.py","stats"]), patch.object(driver,"_main_impl",side_effect=RuntimeError("fixture")), contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit): driver.main()
        self.assertIn("ERROR: RuntimeError",stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
