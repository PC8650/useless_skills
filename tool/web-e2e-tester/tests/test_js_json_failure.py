"""JSON-mode JavaScript evaluation failures must be structured and fail closed."""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dcore import ops
import driver


class JsJsonFailureTests(unittest.TestCase):
    def _run_js(self, json_errors):
        page=Mock(url="https://app.test/",is_closed=Mock(return_value=False))
        page.evaluate.side_effect=RuntimeError("secret token=abc")
        stack=contextlib.ExitStack()
        stack.enter_context(patch.object(ops,"_session_prefixes",return_value=["https://app.test"]))
        guard=stack.enter_context(patch.object(ops,"require_authorized_page",return_value="https://app.test/"))
        stack.enter_context(patch.object(ops,"inject_api_hook"))
        stack.enter_context(patch.object(ops,"resolve_nav",return_value=[]))
        stack.enter_context(patch.object(ops,"get_current_goal",return_value=None))
        stack.enter_context(patch.object(ops,"drain_cdp_network",return_value=[]))
        stack.enter_context(patch.object(ops,"drain_api_log",return_value=[]))
        append=stack.enter_context(patch.object(ops,"append_step",return_value=1))
        return page,stack,guard,append

    def test_json_mode_raises_before_step_append(self):
        page,stack,guard,append=self._run_js(True)
        with stack, patch("builtins.print"):
            with self.assertRaisesRegex(RuntimeError,"js_execution_failed:RuntimeError"):
                ops.run_js(page,"fixture","main","1+1",json_errors=True)
        append.assert_not_called()
        self.assertGreaterEqual(guard.call_count,2)

    def test_legacy_mode_preserves_no_return_step_behavior(self):
        page,stack,guard,append=self._run_js(False)
        stderr=io.StringIO()
        with stack, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
            seq=ops.run_js(page,"fixture","main","1+1")
        self.assertEqual(seq,1)
        append.assert_called_once()
        self.assertIn("JavaScript execution failed: RuntimeError",stderr.getvalue())

    def test_driver_wraps_js_failure_with_action_phase_and_redacts_detail(self):
        stderr=io.StringIO()
        argv=["driver.py","js","--session","fixture","--code","1+1","--json-errors"]
        with patch.object(sys,"argv",argv), patch.object(driver,"_main_impl",side_effect=RuntimeError("js_execution_failed:secret token=abc")), contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit): driver.main()
        data=json.loads(stderr.getvalue())
        self.assertEqual(data["error"],"js_execution_failed")
        self.assertEqual(data["phase"],"action")
        self.assertNotIn("abc",stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
