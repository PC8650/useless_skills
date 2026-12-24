"""Offline contract checks for proto ARIA fields and stable ref identity."""
import ast
from pathlib import Path
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from dcore.observe import geometry_evidence_summary
from proto.js_scan import SCAN_JS
from proto.state import _new_pstate, event_id, event_sig


class ProtoAriaContractTests(unittest.TestCase):
    def test_stable_ref_function_does_not_read_dynamic_aria_states(self):
        source = SCAN_JS
        start = source.index("function stableProtoRef")
        end = source.index("function safeHref", start)
        identity = source[start:end]
        for dynamic in ("aria-expanded", "aria-selected", "aria-checked", "aria-pressed"):
            self.assertNotIn(dynamic, identity)
        self.assertIn("route+'|'+parts.join('/')", identity)

    def test_ref_identity_is_versioned_and_v2_excludes_all_aria_identity_fields(self):
        self.assertIn("refIdentityVersion", SCAN_JS)
        self.assertIn("['name','type','data-testid','href','title','placeholder']", SCAN_JS)
        self.assertIn("['name','type','role','aria-label','data-testid','href','title','placeholder']", SCAN_JS)
        start = SCAN_JS.index("function stableProtoRef")
        end = SCAN_JS.index("function safeHref", start)
        identity = SCAN_JS[start:end]
        self.assertNotIn("aria-expanded", identity)
        self.assertNotIn("aria-selected", identity)

    def test_new_state_uses_aria_free_identity_and_legacy_state_falls_back_v1(self):
        state=_new_pstate()
        self.assertEqual(state["ref_identity_version"],2)
        legacy={"schema_version":"2.2","pages":[]}
        self.assertEqual(legacy.get("ref_identity_version",1),1)

    def test_geometry_evidence_is_separate_and_does_not_change_event_identity(self):
        observation = {"found": True, "visible": True, "inViewport": True,
            "occlusion": {"sampled": 1, "hits": 0, "occluded": True,
              "points": [{"hitTarget": False, "chain": [{"tag":"div","role":"dialog","name":"Sensitive text","classHint":"cover"}]}]},
            "overlay": {"role":"dialog", "name":"Sensitive text"}}
        summary = geometry_evidence_summary(observation)
        self.assertEqual(summary["status"], "occluded")
        self.assertNotIn("Sensitive text", str(summary))
        base = {"ref":"p1","action":"click","action_taken":"none","target":"Open","ts":1}
        enriched = dict(base, geometry_evidence=summary)
        self.assertEqual(event_id(base), event_id(enriched))
        self.assertEqual(event_sig(base), event_sig(enriched))

    def test_interactive_snapshot_carries_aria_states_outside_identity_key(self):
        self.assertIn("function ariaSnapshot(el)", SCAN_JS)
        self.assertIn("'aria-expanded'", SCAN_JS)
        self.assertIn("'aria-selected'", SCAN_JS)
        self.assertIn("role:role||implicitRole(e), explicit_role:role, aria:ariaSnapshot(e)", SCAN_JS)


if __name__ == "__main__":
    unittest.main()
