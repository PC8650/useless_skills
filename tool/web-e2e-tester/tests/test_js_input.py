"""Shell-independent JavaScript input source tests; no page or browser is launched."""
import base64
import io
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from driver import MAX_JS_INPUT_BYTES, _resolve_js_input
from dcore import ops



class JsInputSourceTests(unittest.TestCase):
    def test_inline_file_stdin_and_base64_resolve_to_identical_source(self):
        source = "(() => {\r\n  return '你好';\r\n})()"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "code.js"
            path.write_bytes(source.encode("utf-8"))
            self.assertEqual(_resolve_js_input(code=source), source)
            self.assertEqual(_resolve_js_input(code_file=str(path)), source)
            self.assertEqual(_resolve_js_input(code_stdin=True, stdin_stream=io.StringIO(source)), source)
            payload = base64.b64encode(source.encode("utf-8")).decode("ascii")
            self.assertEqual(_resolve_js_input(code_base64=payload), source)

    def test_explicit_evaluation_kinds_and_legacy_keep_whitelist_checks(self):
        from contextlib import ExitStack
        from unittest.mock import Mock, patch
        cases = [("expression", "1 + 1", "1 + 1"),
                 ("body", "return 2", "async () => {\nreturn 2\n}"),
                 ("function", "() => 3", "(() => 3)()")]
        for kind, source, expected in cases:
            page=Mock(url="https://app.test/",is_closed=Mock(return_value=False))
            page.evaluate.return_value=7
            with self.subTest(kind=kind), ExitStack() as stack:
                guard=stack.enter_context(patch.object(ops,"require_authorized_page",return_value="https://app.test/"))
                stack.enter_context(patch.object(ops,"_session_prefixes",return_value=["https://app.test"]))
                for name in ("inject_api_hook",): stack.enter_context(patch.object(ops,name))
                stack.enter_context(patch.object(ops,"resolve_nav",return_value=[]))
                stack.enter_context(patch.object(ops,"get_current_goal",return_value=None))
                stack.enter_context(patch.object(ops,"drain_cdp_network",return_value=[]))
                stack.enter_context(patch.object(ops,"drain_api_log",return_value=[]))
                stack.enter_context(patch.object(ops,"append_step",return_value=1))
                stack.enter_context(patch("builtins.print"))
                self.assertEqual(ops.run_js(page,"fixture","main",source,code_kind=kind),1)
            self.assertEqual(page.evaluate.call_args.args[0],expected)
            self.assertGreaterEqual(guard.call_count,3)

    def test_legacy_wrapper_heuristic_remains_default(self):
        from contextlib import ExitStack
        from unittest.mock import Mock, patch
        page=Mock(url="https://app.test/",is_closed=Mock(return_value=False))
        page.evaluate.return_value=7
        with ExitStack() as stack:
            stack.enter_context(patch.object(ops,"_session_prefixes",return_value=["https://app.test"]))
            stack.enter_context(patch.object(ops,"require_authorized_page",return_value="https://app.test/"))
            for name in ("inject_api_hook",): stack.enter_context(patch.object(ops,name))
            stack.enter_context(patch.object(ops,"resolve_nav",return_value=[]))
            stack.enter_context(patch.object(ops,"get_current_goal",return_value=None))
            stack.enter_context(patch.object(ops,"drain_cdp_network",return_value=[]))
            stack.enter_context(patch.object(ops,"drain_api_log",return_value=[]))
            stack.enter_context(patch.object(ops,"append_step",return_value=1))
            stack.enter_context(patch("builtins.print"))
            ops.run_js(page,"fixture","main","return 7")
        self.assertIn("(() => {",page.evaluate.call_args.args[0])

    def test_exactly_one_source_and_non_empty_input_are_required(self):
        with self.assertRaisesRegex(ValueError, "exactly one"):
            _resolve_js_input()
        with self.assertRaisesRegex(ValueError, "exactly one"):
            _resolve_js_input(code="1", code_stdin=True, stdin_stream=io.StringIO("2"))
        with self.assertRaisesRegex(ValueError, "must not be empty"):
            _resolve_js_input(code="  ")

    def test_file_encoding_missing_path_and_size_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.js"
            path.write_bytes(bytes([0xff, 0xfe]))
            with self.assertRaisesRegex(ValueError, "valid UTF-8"):
                _resolve_js_input(code_file=str(path))
            with self.assertRaisesRegex(ValueError, "Cannot read"):
                _resolve_js_input(code_file=str(path.with_name("missing.js")))
            path.write_bytes(b"x" * (MAX_JS_INPUT_BYTES + 1))
            with self.assertRaisesRegex(ValueError, "1 MiB"):
                _resolve_js_input(code_file=str(path))

    def test_stdin_base64_and_inline_size_are_bounded(self):
        with self.assertRaisesRegex(ValueError, "1 MiB"):
            _resolve_js_input(code_stdin=True, stdin_stream=io.StringIO("x" * (MAX_JS_INPUT_BYTES + 1)))
        with self.assertRaisesRegex(ValueError, "1 MiB"):
            _resolve_js_input(code="x" * (MAX_JS_INPUT_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "valid standard Base64"):
            _resolve_js_input(code_base64="not-base64!")
        too_large = base64.b64encode(b"x" * (MAX_JS_INPUT_BYTES + 1)).decode("ascii")
        with self.assertRaisesRegex(ValueError, "1 MiB"):
            _resolve_js_input(code_base64=too_large)


if __name__ == "__main__":
    unittest.main()
