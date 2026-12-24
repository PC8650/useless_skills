"""Read-only shared DOM observation contract and opt-in browser behavior tests."""
import contextlib
import io
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dcore import ops
from dcore import interact
from dcore.observe import OBSERVE_ELEMENT_JS, OBSERVE_ELEMENTS_JS, SHARED_TOAST_OBSERVER_JS, drain_shared_toasts, geometry_evidence_summary, install_shared_toast_observer, observe_element, observe_elements, occlusion_diagnostic


class TestDumpDeepIntegration(unittest.TestCase):
    def _run_dump(self, deep):
        page = Mock(url="https://app.test/")
        page.title.return_value = "Fixture"
        page.evaluate.return_value = {"audit": "[0] <button> Open", "console": "[0] <button> Open"}
        output = io.StringIO()
        with contextlib.ExitStack() as stack:
            for target, name, value in (
                (ops, "_session_prefixes", ["https://app.test"]),
                (ops, "require_authorized_page", "https://app.test/"),
                (ops, "load_state", {}),
                (ops, "resolve_nav", []),
                (ops, "get_current_goal", None),
                (ops, "drain_cdp_network", []),
            ):
                stack.enter_context(patch.object(target, name, return_value=value))
            stack.enter_context(patch.object(ops, "inject_api_hook"))
            observe = stack.enter_context(patch.object(ops, "observe_elements", return_value=[{"id":"0","role":"button","states":{"aria-expanded":"false"}}]))
            append = stack.enter_context(patch.object(ops, "append_step"))
            stack.enter_context(contextlib.redirect_stdout(output))
            ops.dump_ui(page, "fixture", "main", shot=False, deep=deep)
        return output.getvalue(), observe, append

    def test_default_dump_keeps_original_output_without_deep_observer(self):
        output, observe, append = self._run_dump(False)
        self.assertNotIn("Deep DOM/ARIA", output)
        observe.assert_not_called()
        append.assert_called_once()
        self.assertIn("[0] <button> Open", output)

    def test_deep_dump_adds_diagnostic_stdout_but_archives_legacy_audit_only(self):
        output, observe, append = self._run_dump(True)
        self.assertIn("Deep DOM/ARIA observations", output)
        self.assertIn('"aria-expanded": "false"', output)
        observe.assert_called_once()
        self.assertEqual(append.call_args.args[3], "提取页面交互元素 (1 个)")


class TestObservationContract(unittest.TestCase):
    def test_helper_is_read_only_and_has_bounded_geometry_sampling(self):
        self.assertIn("document.elementFromPoint", OBSERVE_ELEMENT_JS)
        self.assertIn("aria-expanded", OBSERVE_ELEMENT_JS)
        self.assertIn("aria-selected", OBSERVE_ELEMENT_JS)
        self.assertIn("Math.min(5", OBSERVE_ELEMENT_JS)
        self.assertNotIn("setAttribute(", OBSERVE_ELEMENT_JS)
        self.assertNotIn("removeAttribute(", OBSERVE_ELEMENT_JS)
        self.assertNotIn(".click(", OBSERVE_ELEMENT_JS)
        self.assertNotIn(".focus(", OBSERVE_ELEMENT_JS)

    def test_test_toast_adapter_merges_legacy_and_shared_logs_as_strings(self):
        page=Mock()
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(interact,"install_shared_toast_observer",side_effect=RuntimeError("observer unavailable")))
            stack.enter_context(patch.object(interact,"drain_shared_toasts",return_value=[{"text":"Saved"},{"text":"Required"}]))
            stack.enter_context(patch.object(page,"evaluate",side_effect=["hooked",["error:Required","Saved"]]))
            self.assertEqual(interact.hook_ui_messages(page), "hooked")
            messages=interact.drain_ui_messages(page)
        self.assertEqual(messages,["error:Required","Saved","Required"])
        self.assertTrue(all(isinstance(item,str) for item in messages))

    def test_occlusion_diagnostic_is_non_blocking_and_conservative(self):
        blocked = occlusion_diagnostic({"found": True, "occlusion": {"sampled": 1, "hits": 0, "occluded": True,
            "points": [{"hitTarget": False, "chain": [{"tag":"div","role":"dialog","name":"Editor"}]}]}})
        unknown = occlusion_diagnostic({"found": True, "occlusion": {"sampled": 0, "uncertain": True}})
        clear = occlusion_diagnostic({"found": True, "occlusion": {"sampled": 1, "hits": 1, "occluded": False}})
        self.assertEqual(blocked["status"], "occluded")
        self.assertIn("action will proceed", blocked["hint"])
        self.assertIn("dialog", blocked["occluder"])
        self.assertEqual(unknown["status"], "unknown")
        self.assertEqual(clear["status"], "clear")

    def test_observation_and_toast_collectors_redact_common_sensitive_values(self):
        for script in (OBSERVE_ELEMENT_JS, OBSERVE_ELEMENTS_JS, SHARED_TOAST_OBSERVER_JS):
            self.assertIn("authorization", script)
            self.assertIn("<redacted>", script)
        observation={"found":True,"visible":True,"inViewport":True,"overlay":{"role":"dialog","name":"safe"},
            "occlusion":{"sampled":1,"hits":0,"occluded":True,"points":[{"hitTarget":False,"chain":[{"tag":"div","role":"token=secret-value","classHint":"x"}]}]}}
        self.assertNotIn("secret-value",str(geometry_evidence_summary(observation)))

    def test_toast_observer_has_aria_first_and_bounded_fixed_fallback(self):
        self.assertIn("[role=alert],[role=status],[aria-live]", SHARED_TOAST_OBSERVER_JS)
        self.assertIn("fixed-geometry", SHARED_TOAST_OBSERVER_JS)
        self.assertIn("__e2eToastLog", SHARED_TOAST_OBSERVER_JS)
        self.assertIn("__protoToastLog", SHARED_TOAST_OBSERVER_JS)
        self.assertIn("length>30", SHARED_TOAST_OBSERVER_JS)

    def test_adapter_passes_only_selector_and_sample_limit_to_page_evaluate(self):
        page = Mock()
        page.evaluate.return_value = {"found": True, "occlusion": {"sampled": 3}}
        self.assertEqual(observe_element(page, '[data-agent-id="2"]', 3),
                         {"found": True, "occlusion": {"sampled": 3}})
        page.evaluate.assert_called_once_with(OBSERVE_ELEMENT_JS, '[data-agent-id="2"]', 3)


@unittest.skipUnless(os.environ.get("WEB_E2E_BROWSER_PATH"),
                     "Set WEB_E2E_BROWSER_PATH to opt in to browser fixtures")
class TestObservationBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        from dcore.browser import resolve_browser_executable
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        cls.browser = cls.pw.chromium.launch(headless=True,
            executable_path=resolve_browser_executable(os.environ["WEB_E2E_BROWSER_PATH"]),
            args=["--no-proxy-server", "--disable-background-networking"])
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.context = self.browser.new_context()
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.page.set_content("""<!doctype html><main>
          <div role="dialog" aria-label="Editor" aria-modal="true">
            <button id="target" aria-label="Expand details" aria-expanded="false">Open</button>
          </div>
        </main>""")

    def test_reads_aria_geometry_and_overlay_without_mutating_target(self):
        before = self.page.locator("#target").evaluate("e => e.outerHTML")
        result = observe_element(self.page, "#target", 4)
        after = self.page.locator("#target").evaluate("e => e.outerHTML")
        self.assertTrue(result["found"])
        self.assertEqual(result["role"], "button")
        self.assertEqual(result["states"]["aria-expanded"], "false")
        self.assertEqual(result["overlay"]["name"], "Editor")
        self.assertLessEqual(result["occlusion"]["sampled"], 4)
        self.assertEqual(before, after)

    def test_detects_external_overlay_occlusion_without_clicking_or_rewriting_refs(self):
        self.page.evaluate("""() => {
          const cover=document.createElement('div'); cover.id='cover';
          Object.assign(cover.style,{position:'fixed',left:'0',top:'0',width:'100vw',height:'100vh',zIndex:'9999'});
          document.body.appendChild(cover);
        }""")
        before = self.page.locator("#target").evaluate("e => e.outerHTML")
        result = observe_element(self.page, "#target", 5)
        after = self.page.locator("#target").evaluate("e => e.outerHTML")
        self.assertTrue(result["occlusion"]["occluded"])
        self.assertEqual(before, after)

    def test_shared_toast_observer_adapters_preserve_channel_payload_shape(self):
        self.page.set_content("<main><div id='live' role='status' aria-live='polite'></div></main>")
        install_shared_toast_observer(self.page, "test")
        install_shared_toast_observer(self.page, "proto")
        self.page.locator("#live").evaluate("e => e.textContent='Saved successfully'")
        self.page.wait_for_timeout(0)
        test_items=drain_shared_toasts(self.page,"test")
        proto_items=drain_shared_toasts(self.page,"proto")
        self.assertTrue(any(x.get("text")=="Saved successfully" for x in test_items))
        self.assertIn("Saved successfully",proto_items)


if __name__ == "__main__":
    unittest.main()
