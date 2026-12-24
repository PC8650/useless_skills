# -*- coding: utf-8 -*-
"""Offline DOM capability fixtures. Fixtures validate scanner behavior; they are not target-page specifications."""
import os
import sys
import unittest

from playwright.sync_api import sync_playwright

SCRIPTS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "scripts"))
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
from dcore.browser import resolve_browser_executable
from proto.js_scan import SCAN_JS
from proto.js_tap import ZONE_SIG_JS, PANEL_PRE_JS, PANEL_JS, OVERLAY_JS, GRID_MARK_JS, CONFIRM_DIALOG_JS


FIXTURES = {
    "native-controls": """
      <form><label for='q'>Query</label><input id='q' value='alpha'>
      <label for='s'>Choice</label><select id='s'><option>A</option><option selected>B</option></select></form>
      <button type='button'>Native button</button>
    """,
    "aria-grid": """
      <div role='grid' aria-rowcount='2'><div role='row'><span role='columnheader'>A</span><span role='columnheader'>B</span></div>
      <div role='row'><span role='gridcell'>x</span><span role='gridcell'>y</span></div></div>
    """,
    "nonsemantic-click": """
      <div id='custom' style='cursor:pointer' onclick='this.setAttribute("aria-pressed", this.getAttribute("aria-pressed")!=="true")' tabindex='0'>Custom action</div>
    """,
    "sticky-scroll": """
      <div id='scroller' style='height:90px;width:220px;overflow:auto'><div style='height:300px;width:600px'>
      <table><thead><tr><th style='position:sticky;top:0;left:0'>Frozen candidate</th><th>Other</th></tr></thead>
      <tbody><tr><td>1</td><td>row</td></tr></tbody></table></div></div>
    """,
    "conditional-branch": """
      <button id='reveal' aria-expanded='false' aria-controls='conditional'>Reveal</button>
      <div id='conditional' hidden></div>
      <script>document.getElementById('reveal').addEventListener('click',function(){
        var p=document.getElementById('conditional');p.hidden=false;p.innerHTML='<button aria-label="New conditional action">New action</button>';
        this.setAttribute('aria-expanded','true');});</script>
    """,
    "open-shadow-boundary": """
      <div id='host'></div><script>document.getElementById('host').attachShadow({mode:'open'}).innerHTML='<button>Inside open root</button>';</script>
    """,
    "fixed-div-grid": """
      <div id='grid' class='vxe-grid' style='position:fixed;right:0;top:0;width:180px;height:120px;overflow:auto'>
       <div role='row'><span role='columnheader'>Action</span></div>
       <div role='row'><span role='cell'><button>Delete</button></span></div>
       <div role='row'><span role='cell'><button>Edit</button></span></div>
      </div>
    """,
    "empty-dialog-shell": """
      <div role='dialog' aria-modal='true' style='position:fixed;left:10px;top:10px;width:240px;height:120px'></div>
      <div role='dialog' style='position:fixed;left:-900px;top:10px;width:240px;height:120px'>Offscreen shell</div>
      <div role='dialog' style='position:fixed;left:10px;top:10px;width:240px;height:120px;opacity:0'>Transparent shell</div>
      <div class='el-overlay' style='position:fixed;left:0;top:0;width:100vw;height:100vh'></div>
    """,
    "conditional-menu": """
      <button id='open'>Open menu</button>
      <div id='menu' role='listbox' style='display:none;position:fixed;left:40px;top:40px;width:180px;height:90px'>
       <button role='option'>First</button><button role='option'>Second</button></div>
      <script>document.getElementById('open').addEventListener('click',()=>document.getElementById('menu').style.display='block');</script>
    """,
    "confirmation-dialog": """
      <div role='alertdialog' aria-label='Confirm action' style='position:fixed;left:180px;top:120px;width:420px;height:220px;background:white'>
       <h2>Confirm action</h2><p>Continue with this prototype branch?</p>
       <button onclick="this.closest('[role=alertdialog]').setAttribute('data-cancel-clicked','true')">Cancel</button>
       <button class='primary' onclick="this.closest('[role=alertdialog]').setAttribute('data-confirm-clicked','true')">Continue</button></div>
    """,
    "ordinary-editor-dialog": """
      <div role='dialog' aria-label='Edit record' style='position:fixed;left:180px;top:120px;width:420px;height:220px;background:white'>
       <h2>Edit record</h2><input aria-label='Name'><button>Cancel</button><button>Save</button></div>
    """,
}


@unittest.skipUnless(os.environ.get('WEB_E2E_BROWSER_PATH'), 'Set WEB_E2E_BROWSER_PATH to opt in to browser fixtures')
class ProtoDomMatrixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        exe = resolve_browser_executable(os.environ['WEB_E2E_BROWSER_PATH'])
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        cls.browser = cls.pw.chromium.launch(headless=True, executable_path=exe,
                                              args=['--no-proxy-server', '--disable-background-networking'])
        cls.addClassCleanup(cls.browser.close)
        cls.context = cls.browser.new_context(viewport={"width": 1024, "height": 768})
        cls.addClassCleanup(cls.context.close)
        cls.context.route("**/*", lambda route: route.abort())

    def scan(self, fixture):
        page = self.context.new_page()
        page.set_content("<!doctype html><html><head><meta charset='utf-8'></head><body>" + fixture + "</body></html>")
        result = page.evaluate(SCAN_JS)
        return page, result

    def test_native_form_semantics_and_options(self):
        page, snap = self.scan(FIXTURES["native-controls"])
        try:
            self.assertEqual(len(snap["forms"]), 2)
            select = next(x for x in snap["forms"] if x["type"] == "select")
            self.assertEqual(len(select["options"]), 2)
            self.assertTrue(any(x["text"] == "Native button" for x in snap["interactive"]))
        finally:
            page.close()

    def test_aria_state_is_observed_without_changing_stable_ref(self):
        page, before = self.scan('<div id="mount"><button aria-label="Details" aria-expanded="false">Open</button></div>')
        try:
            item1 = next(x for x in before["interactive"] if x.get("text") == "Open")
            page.locator("button").evaluate("e => e.setAttribute('aria-expanded','true')")
            after = page.evaluate(SCAN_JS)
            item2 = next(x for x in after["interactive"] if x.get("text") == "Open")
            self.assertEqual(item1["role"], "button")
            self.assertEqual(item1["aria"]["aria-expanded"], "false")
            self.assertEqual(item2["aria"]["aria-expanded"], "true")
            self.assertEqual(item1["ref"], item2["ref"])
        finally:
            page.close()

    def test_aria_grid_is_read_without_framework_classes(self):
        page, snap = self.scan(FIXTURES["aria-grid"])
        try:
            self.assertTrue(any(t["kind"] == "generic" and t["rowCount"] == 1 for t in snap["tables"]))
        finally:
            page.close()

    def test_scan_exposes_safe_href_and_structural_path_for_scope_review(self):
        page, snap = self.scan("<nav><a href='#/area/item?token=secret'>Open item</a></nav>")
        try:
            item = next(x for x in snap["interactive"] if x.get("text") == "Open item")
            self.assertEqual(item.get("href"), "#/area/item")
            self.assertTrue(item.get("path"))
        finally:
            page.close()

    def test_nonsemantic_pointer_candidate_is_discovered(self):
        page, snap = self.scan(FIXTURES["nonsemantic-click"])
        try:
            self.assertTrue(any(x["text"] == "Custom action" for x in snap["interactive"]))
        finally:
            page.close()

    def test_scroll_container_and_sticky_are_candidates_not_verified_claims(self):
        page, snap = self.scan(FIXTURES["sticky-scroll"])
        try:
            self.assertTrue(any(x["scrollableY"] and x["scrollHeight"] > x["clientHeight"] for x in snap["containers"]))
            self.assertTrue(any(x.get("freeze_candidate", {}).get("verified") is False for t in snap["tables"] for x in t["columns"]))
        finally:
            page.close()

    def test_conditional_action_appears_after_trigger_and_is_scannable(self):
        page, before = self.scan(FIXTURES["conditional-branch"])
        try:
            before_refs = {x["ref"] for x in before["interactive"]}
            sig_before = page.evaluate(ZONE_SIG_JS)
            page.get_by_role("button", name="Reveal").click()
            sig_after = page.evaluate(ZONE_SIG_JS)
            after = page.evaluate(SCAN_JS)
            new_items = [x for x in after["interactive"] if x["ref"] not in before_refs]
            self.assertNotEqual(sig_before["visibleShape"], sig_after["visibleShape"])
            self.assertTrue(any(x["text"] == "New action" for x in new_items))
        finally:
            page.close()

    def test_located_row_is_captured_in_tables_and_signature(self):
        page = self.context.new_page()
        page.set_content("<!doctype html><html><body><table><tbody>"
                         "<tr><td>R1</td></tr><tr aria-selected='true'><td>R2</td></tr>"
                         "</tbody></table></body></html>")
        try:
            snap = page.evaluate(SCAN_JS)
            located = [t.get("located_row") for t in snap["tables"] if t.get("located_row")]
            self.assertTrue(located and located[0]["evidence"] == "aria-selected-or-current")
            self.assertIn("R2", located[0]["cell_previews"])
            sig1 = page.evaluate(ZONE_SIG_JS)
            page.locator("tr[aria-selected]").evaluate("e=>e.removeAttribute('aria-selected')")
            sig2 = page.evaluate(ZONE_SIG_JS)
            self.assertNotEqual(sig1["locatedRows"], sig2["locatedRows"])
        finally:
            page.close()

    def test_grid_mark_covers_unscanned_page_before_panel_diff(self):
        page = self.context.new_page()
        page.set_content("<!doctype html><html><body>" + FIXTURES["fixed-div-grid"] + "</body></html>")
        try:
            marked = page.evaluate(GRID_MARK_JS)
            self.assertGreaterEqual(marked, 1)
            page.evaluate(PANEL_PRE_JS)
            self.assertIsNone(page.evaluate(PANEL_JS))
            page.evaluate("()=>{var m=document.createElement('div');m.id='dd';m.style.cssText='position:fixed;left:10px;top:160px;width:180px;height:80px';m.setAttribute('role','listbox');m.innerHTML='<button role=option>A</button><button role=option>B</button>';document.body.appendChild(m)}")
            panel = page.evaluate(PANEL_JS)
            self.assertIsNotNone(panel)
            self.assertEqual(panel["kind"], "option-list")
        finally:
            page.close()

    def test_fixed_div_grid_is_not_misclassified_as_panel(self):
        page, snap = self.scan(FIXTURES["fixed-div-grid"])
        try:
            self.assertEqual(page.locator('#grid').get_attribute('data-proto-grid-region'), 'true')
            page.evaluate(PANEL_PRE_JS)
            self.assertIsNone(page.evaluate(PANEL_JS))
        finally:
            page.close()

    def test_empty_persistent_dialog_shell_is_not_an_overlay(self):
        page, snap = self.scan(FIXTURES["empty-dialog-shell"])
        try:
            self.assertEqual(snap["overlays"], [])
            self.assertIsNone(page.evaluate(OVERLAY_JS))
            page.locator('[role=dialog]').nth(0).evaluate("e=>e.innerHTML='<h2>Real dialog</h2><button>Close</button>'")
            overlay = page.evaluate(OVERLAY_JS)
            self.assertIsNotNone(overlay)
            self.assertEqual(overlay["kind"], "dialog")
            self.assertEqual(page.evaluate(OVERLAY_JS), overlay)
        finally:
            page.close()

    def test_confirmation_dialog_positive_buttons_are_distinguished_from_cancel(self):
        page, snap = self.scan(FIXTURES["confirmation-dialog"])
        try:
            by_text = {x["text"]: x for x in snap["interactive"]}
            self.assertEqual(by_text["Continue"]["action_class"], "confirmation_candidate")
            self.assertNotEqual(by_text["Cancel"]["action_class"], "confirmation_candidate")
        finally:
            page.close()

    def test_confirmation_dialog_helper_clicks_positive_not_cancel(self):
        page, _ = self.scan(FIXTURES["confirmation-dialog"])
        try:
            result = page.evaluate(CONFIRM_DIALOG_JS)
            self.assertTrue(result["clicked"])
            self.assertEqual(result["text"], "Continue")
            self.assertEqual(page.locator("[role=alertdialog]").get_attribute("data-confirm-clicked"), "true")
            self.assertIsNone(page.locator("[role=alertdialog]").get_attribute("data-cancel-clicked"))
        finally:
            page.close()

    def test_ordinary_editor_dialog_save_is_not_auto_confirmation(self):
        page, snap = self.scan(FIXTURES["ordinary-editor-dialog"])
        try:
            by_text = {x["text"]: x for x in snap["interactive"]}
            self.assertNotEqual(by_text["Save"]["action_class"], "confirmation_candidate")
        finally:
            page.close()

    def test_overlay_inventory_captures_internal_interactive_refs(self):
        page, snap = self.scan("<button id='open'>Open</button><div role='dialog' aria-label='Edit' style='position:fixed;left:20px;top:20px;width:300px;height:180px'><label>Name</label><input aria-label='Name'><button>Cancel</button><button>Save</button></div>")
        try:
            self.assertEqual(len(snap["overlays"]), 1)
            overlay = snap["overlays"][0]
            self.assertTrue(overlay.get("ref"))
            self.assertTrue(overlay.get("interactive_refs"))
            refs = set(overlay.get("interactive_refs", []))
            self.assertTrue({x["ref"] for x in snap["interactive"] if x.get("text") in ("Cancel", "Save")}.issubset(refs))
        finally:
            page.close()

    def test_empty_fixed_container_is_not_a_panel(self):
        page = self.context.new_page()
        page.set_content("<div id='root'></div>")
        try:
            page.evaluate(PANEL_PRE_JS)
            page.locator('#root').evaluate("e=>{var x=document.createElement('div');x.id='empty';x.style.cssText='position:fixed;left:20px;top:20px;width:200px;height:100px';e.appendChild(x)}")
            self.assertIsNone(page.evaluate(PANEL_JS))
        finally:
            page.close()

    def test_new_semantic_menu_is_panel_but_fixed_grid_is_not(self):
        page, _ = self.scan(FIXTURES["conditional-menu"])
        try:
            page.evaluate(PANEL_PRE_JS)
            self.assertIsNone(page.evaluate(PANEL_JS))
            page.get_by_role("button", name="Open menu").click()
            panel = page.evaluate(PANEL_JS)
            self.assertIsNotNone(panel)
            self.assertEqual(panel["kind"], "option-list")
        finally:
            page.close()

    def test_ref_is_stable_when_same_structural_node_is_recreated(self):
        page, before = self.scan("<div id='mount'><button aria-label='Action'>Open</button></div>")
        try:
            ref1 = next(x["ref"] for x in before["interactive"] if x.get("text") == "Open")
            page.locator('#mount').evaluate("e=>{e.innerHTML='';var b=document.createElement('button');b.setAttribute('aria-label','Action');b.textContent='Open';e.appendChild(b)}")
            after = page.evaluate(SCAN_JS)
            ref2 = next(x["ref"] for x in after["interactive"] if x.get("text") == "Open")
            self.assertEqual(ref1, ref2)
        finally:
            page.close()

    def test_ref_is_stable_when_same_structural_node_is_recreated(self):
        page, first = self.scan("<div id='mount'><button aria-label='Action'>Open</button></div>")
        try:
            first_ref = next(x["ref"] for x in first["interactive"] if x.get("text") == "Open")
            page.locator('#mount').evaluate("e=>e.innerHTML='<button aria-label=\\\"Action\\\">Open</button>'")
            second = page.evaluate(SCAN_JS)
            second_ref = next(x["ref"] for x in second["interactive"] if x.get("text") == "Open")
            self.assertEqual(first_ref, second_ref)
        finally:
            page.close()

    def test_open_shadow_root_is_reported_as_observation_boundary(self):
        page, snap = self.scan(FIXTURES["open-shadow-boundary"])
        try:
            self.assertEqual(len(snap["shadow_roots"]), 1)
            # Scanner does not traverse into the root yet; it must not silently claim its controls were scanned.
            self.assertFalse(any(x["text"] == "Inside open root" for x in snap["interactive"]))
        finally:
            page.close()


if __name__ == "__main__":
    unittest.main()
