"""Error envelope contract tests."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dcore.errors import encode_error, error_envelope, parse_error_envelope


class ErrorEnvelopeTests(unittest.TestCase):
    def test_envelope_has_stable_fields_and_json_encoding(self):
        encoded = encode_error("page_denied", "guard", {"kind":"ref","id":"p3"}, "Use an authorized page")
        data = json.loads(encoded)
        self.assertEqual(set(data), {"error","phase","target","hint"})
        self.assertEqual(data["target"], {"kind":"ref","id":"p3"})

    def test_invalid_phase_falls_back_and_sensitive_values_are_redacted(self):
        data = error_envelope("failed https://outside.test/a?token=abc", "bad", {
            "kind":"url", "id":"https://outside.test", "path":"a", "secret":"should-drop"},
            "Check Authorization: Bearer secret-value", "cookie=abc https://internal.test/x")
        self.assertEqual(data["phase"], "unknown")
        self.assertNotIn("outside.test", json.dumps(data))
        self.assertNotIn("secret-value", json.dumps(data))
        self.assertNotIn("secret", data["target"])
        self.assertEqual(data["target"]["path"], "a")

    def test_external_envelope_is_shape_checked_and_resanitized(self):
        valid=encode_error("child_failed","child_process",{"kind":"command","command":"scan"},"Retry only after review.","https://outside.test/x token=abc")
        parsed=parse_error_envelope(valid)
        self.assertEqual(parsed["phase"],"child_process")
        self.assertNotIn("outside.test",json.dumps(parsed))
        self.assertNotIn("abc",json.dumps(parsed))
        for raw in ('{}','{"error":4,"phase":"action"}','{"error":"x","phase":"unknown","target":"oops"}',
                    '{"error":"x","phase":"bad","hint":"h"}'):
            self.assertIsNone(parse_error_envelope(raw))

    def test_detail_is_bounded_and_control_chars_removed(self):
        data = error_envelope("x", "action", detail="a\n" + "b" * 1000)
        self.assertNotIn("\n", data["detail"])
        self.assertLessEqual(len(data["detail"]), 500)


if __name__ == "__main__":
    unittest.main()
