"""Wiki review gate tests exercise the production CLI with temporary synthetic Wiki data only."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import wiki
import wiki_review
import driver


def sample_index():
    return {
        "schema_version": "2.0",
        "tech": [{"rel": "tech_fingerprints/ui_example/picker.md", "path": "tech_fingerprints/ui_example/picker.md",
                   "name": "Picker waits", "type": "tech", "scope": "technical", "category": "ui_example",
                   "symptom": "Options appear after an async wait", "target": "Picker", "framework": "ui_example",
                   "system": "generic", "keywords": ["picker", "async"], "tags": ["picker"],
                   "lifecycle": "active", "deprecated": False, "confidence": 0.9, "verification_count": 2,
                   "search_text": "Picker waits Options appear after an async wait Picker"}],
        "projects": {"portal": [{"rel": "projects/portal/flows/export.md", "path": "projects/portal/flows/export.md",
                                   "name": "Portal export", "type": "project", "scope": "business",
                                   "category": "portal/flows", "symptom": "Export from orders", "target": "Orders export",
                                   "framework": "", "system": "portal", "keywords": ["export"], "tags": ["orders"],
                                   "lifecycle": "active", "deprecated": False, "confidence": 0.8,
                                   "verification_count": 1, "search_text": "Portal export Export from orders Orders export"}]}}


class WikiReviewLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.wiki_root = root / "wiki"
        self.wiki_root.mkdir()
        self.index_path = self.wiki_root / "index.json"
        self.index_path.write_text(json.dumps(sample_index()), encoding="utf-8")
        self.session_dir = root / "sessions"
        self.session_dir.mkdir()
        self.patches = []
        for name, value in (("WIKI_ROOT", str(self.wiki_root)),
                            ("TECH_DIR", str(self.wiki_root / "tech_fingerprints")),
                            ("PROJECTS_DIR", str(self.wiki_root / "projects")),
                            ("INDEX_FILE", str(self.wiki_root / "index.md")),
                            ("INDEX_JSON", str(self.index_path)),
                            ("SESSION_BASE_DIR", str(self.session_dir))):
            p = patch.object(wiki, name, value)
            p.start()
            self.patches.append(p)
        self.addCleanup(self._stop_patches)

    def _stop_patches(self):
        for p in reversed(self.patches):
            p.stop()

    def _cli(self, *args):
        with patch.object(sys, "argv", ["wiki.py", *map(str, args)]), contextlib.redirect_stdout(io.StringIO()) as output:
            wiki.main()
        return output.getvalue()

    def _review_candidates(self, keywords=("picker", "export")):
        output = self._cli("review", "--session", "session-a", "--project", "portal", "--keyword", *keywords)
        result = json.loads(output)
        self.assertEqual(set(result["searched_domains"]), {"technical", "business"})
        candidates = result["candidates"]
        for candidate in candidates:
            card_path = self.wiki_root / Path(candidate["rel"])
            card_path.parent.mkdir(parents=True, exist_ok=True)
            card_path.write_text("synthetic indexed card body", encoding="utf-8")
            body = self._cli("review-body", "--session", "session-a", "--file", candidate["rel"])
            self.assertEqual(json.loads(body)["rel"], candidate["rel"])
            candidate["body_reviewed"] = True
        searches = [{"domain": domain, "terms": list(keywords)} for domain in ("technical", "business")]
        return searches, candidates

    def _record(self, outcome="new", classification="technical", target=None, candidates=None):
        searches = [{"domain": "technical", "terms": ["picker"]}, {"domain": "business", "terms": ["export"]}]
        if candidates is None:
            candidates = [{"rel": "tech_fingerprints/ui_example/picker.md", "domain": "technical", "plausible": True, "body_reviewed": True},
                          {"rel": "projects/portal/flows/export.md", "domain": "business", "plausible": True, "body_reviewed": True}]
        return wiki_review.record_review(str(self.index_path), str(self.session_dir), "session-a", searches, candidates,
                                         outcome, classification, "Compared both index domains and candidates.",
                                         "Synthetic verified reusable evidence.", target)

    def test_candidates_are_metadata_only_across_technical_and_business(self):
        result = wiki.review_candidates("portal", ["picker", "export"])
        self.assertEqual({card["domain"] for card in result["candidates"]}, {"technical", "business"})
        self.assertTrue(all("body" not in card for card in result["candidates"]))
        self.assertFalse(any(self.wiki_root.rglob("*.md")))

    def test_review_requires_both_domains_and_explicit_evidence(self):
        with self.assertRaisesRegex(ValueError, "both technical and business"):
            wiki_review.record_review(str(self.index_path), str(self.session_dir), "session-a",
                                      [{"domain": "technical", "terms": ["picker"]}], [], "new", "technical", "rationale", "evidence")

    def test_explicit_new_decision_accepts_no_matching_candidates(self):
        record = wiki_review.record_review(str(self.index_path), str(self.session_dir), "session-a",
                                           [{"domain": "technical", "terms": ["absent"]}, {"domain": "business", "terms": ["absent"]}],
                                           [], "new", "technical", "No matching card in either domain.", "Synthetic verified evidence.")
        self.assertEqual(wiki_review.validate_review(str(self.index_path), str(self.session_dir), "session-a",
                                                     "new", None, "technical")["outcome"], "new")
        self.assertEqual(record["candidates"], [])

    def test_new_disposition_requires_plausible_candidate_bodies_reviewed(self):
        with self.assertRaisesRegex(ValueError, "Review every plausible"):
            self._record(candidates=[{"rel": "tech_fingerprints/ui_example/picker.md", "domain": "technical",
                                      "plausible": True, "body_reviewed": False}])

    def test_update_requires_exact_index_path_matching_class_and_reviewed_body(self):
        target = "tech_fingerprints/ui_example/picker.md"
        with self.assertRaisesRegex(ValueError, "reviewed body"):
            self._record("update", "technical", target,
                         [{"rel": target, "domain": "technical", "plausible": True, "body_reviewed": False}])
        self._record("update", "technical", target)
        self.assertEqual(wiki_review.validate_review(str(self.index_path), str(self.session_dir), "session-a",
                                                     "update", target, "technical")["update_target"], target)
        with self.assertRaisesRegex(ValueError, "exact reviewed index target"):
            wiki_review.validate_review(str(self.index_path), str(self.session_dir), "session-a", "update",
                                        "projects/portal/flows/export.md", "technical")

    def test_index_change_invalidates_review_receipt(self):
        record = self._record()
        changed = sample_index()
        changed["tech"][0]["symptom"] = "Changed after review"
        self.index_path.write_text(json.dumps(changed), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "stale index"):
            wiki_review.validate_review(str(self.index_path), str(self.session_dir), "session-a", "new", None, "technical")
        self.assertNotEqual(record["index_fingerprint"], wiki_review._load_index(str(self.index_path))[1])

    def test_tampered_receipt_payload_is_rejected(self):
        record = self._record()
        changed = list(record["candidates"]) + [{"rel": "projects/portal/flows/other.md", "domain": "business"}]
        with self.assertRaisesRegex(ValueError, "supplied review fields differ"):
            wiki_review.validate_review(str(self.index_path), str(self.session_dir), "session-a", "new", None,
                                        "technical", searches=record["searches"], candidates=changed,
                                        rationale=record["rationale"], evidence=record["reusable_evidence"])

    def test_missing_review_blocks_writer_before_target_creation(self):
        with self.assertRaisesRegex(ValueError, "current index review decision"):
            wiki.write("session-a", "New card", "symptom", "solution", tech_key="ui_example",
                       review_decision="new", review_classification="technical")
        self.assertFalse(any(self.wiki_root.rglob("*.md")))

    def test_new_cannot_overwrite_existing_destination(self):
        target = self.wiki_root / "tech_fingerprints" / "ui_example" / "picker.md"
        target.parent.mkdir(parents=True)
        target.write_text("synthetic sentinel", encoding="utf-8")
        self._record(candidates=[])
        receipt = json.loads((self.session_dir / "session-a.wiki_review.json").read_text(encoding="utf-8"))
        with self.assertRaisesRegex(ValueError, "New-card review cannot overwrite"):
            wiki.write("session-a", "picker", "symptom", "solution", tech_key="ui_example",
                       review_decision="new", review_classification="technical",
                       review_searches=receipt["searches"], review_candidates=receipt["candidates"],
                       review_rationale=receipt["rationale"], review_evidence=receipt["reusable_evidence"])
        self.assertEqual(target.read_text(encoding="utf-8"), "synthetic sentinel")

    def test_cli_review_decision_write_create_and_receipt_replay_gate(self):
        searches, candidates = self._review_candidates(("picker", "export"))
        self._cli("review-decision", "--session", "session-a", "--searches", json.dumps(searches),
                  "--candidates-json", json.dumps(candidates), "--outcome", "new", "--classification", "technical",
                  "--rationale", "No exact card applies to this new finding.", "--evidence", "Synthetic repeatable finding.")
        destination = self.wiki_root / "tech_fingerprints" / "ui_example" / "synthetic_new.md"
        self._cli("write", "--session", "session-a", "--title", "synthetic new", "--symptom", "synthetic symptom",
                  "--solution", "synthetic solution", "--tech-key", "ui_example", "--review-decision", "new",
                  "--review-classification", "technical", "--review-searches", json.dumps(searches),
                  "--review-candidates", json.dumps(candidates), "--review-rationale", "No exact card applies to this new finding.",
                  "--review-evidence", "Synthetic repeatable finding.")
        self.assertTrue(destination.is_file())
        self.assertFalse((self.session_dir / "session-a.wiki_review.json").exists())
        with self.assertRaisesRegex(ValueError, "current index review decision"):
            wiki.write("session-a", "replay", "symptom", "solution", tech_key="ui_example",
                       review_decision="new", review_classification="technical")

    def test_cli_update_writes_exact_reviewed_target(self):
        target = self.wiki_root / "tech_fingerprints" / "ui_example" / "picker.md"
        target.parent.mkdir(parents=True)
        target.write_text("---\ntitle: Picker waits\nsymptom: old\n---\n\nold body\n", encoding="utf-8")
        searches, candidates = self._review_candidates(("picker", "export"))
        rel = "tech_fingerprints/ui_example/picker.md"
        self.assertTrue(any(item["rel"] == rel for item in candidates))
        self._cli("review-decision", "--session", "session-a", "--searches", json.dumps(searches),
                  "--candidates-json", json.dumps(candidates), "--outcome", "update", "--classification", "technical",
                  "--update-target", rel, "--rationale", "Exact technical card is reusable.", "--evidence", "Synthetic update evidence.")
        self._cli("write", "--session", "session-a", "--title", "Picker waits", "--symptom", "new symptom",
                  "--solution", "new solution", "--tech-key", "ui_example", "--review-decision", "update",
                  "--review-target", rel, "--review-classification", "technical", "--review-searches", json.dumps(searches),
                  "--review-candidates", json.dumps(candidates), "--review-rationale", "Exact technical card is reusable.",
                  "--review-evidence", "Synthetic update evidence.")
        self.assertIn("new solution", target.read_text(encoding="utf-8"))
        self.assertFalse((self.session_dir / "session-a.wiki_review.json").exists())

    def test_exact_body_reader_accepts_only_current_index_path(self):
        card = self.wiki_root / "tech_fingerprints" / "ui_example" / "picker.md"
        card.parent.mkdir(parents=True)
        card.write_text("synthetic card body", encoding="utf-8")
        result = wiki._read_review_candidate("tech_fingerprints/ui_example/picker.md")
        self.assertEqual(result["body"], "synthetic card body")
        with self.assertRaisesRegex(ValueError, "exactly one current index entry"):
            wiki._read_review_candidate("../../outside.md")

    def test_commit_preserves_drafts_and_postmortem_is_suggestion_only_with_repeated_steps(self):
        wiki.save_drafts("session-a", [{"title": "synthetic", "symptom": "x", "solution": "y",
                                         "project": "portal", "retry_count": 4}])
        steps = self.session_dir / "session-a.steps.jsonl"
        steps.write_text("{\"detail\":\"synthetic repeated action\"}\n{\"detail\":\"synthetic repeated action\"}\n",
                         encoding="utf-8")
        with patch.object(wiki, "write", side_effect=AssertionError("write bypassed review")) as write:
            self.assertEqual(wiki.commit("session-a"), 0)
            wiki.postmortem("session-a", auto_write=True)
            write.assert_not_called()
        self.assertTrue(wiki.load_drafts("session-a"))

    def test_driver_propagates_review_failure(self):
        with patch.object(sys, "argv", ["driver.py", "wiki", "--session", "session-a", "--wiki-cmd", "review",
                                         "--wiki-terms", "picker"]), patch("subprocess.run") as run:
            run.return_value.returncode = 7
            with self.assertRaises(SystemExit) as raised:
                driver.main()
        self.assertEqual(raised.exception.code, 7)


if __name__ == "__main__":
    unittest.main()
