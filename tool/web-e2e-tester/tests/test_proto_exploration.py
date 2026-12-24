import contextlib
import io
import inspect
import os
import sys
import unittest
import uuid
from types import SimpleNamespace
from unittest import mock

SCRIPTS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "scripts"))
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from proto.state import (
    _new_pstate,
    build_coverage,
    enqueue_exploration,
    ensure_state,
    make_state_id,
    resolve_exploration,
    reconcile_tap_tasks,
    record_tap_task_completion,
    complete_scan_task,
    complete_scroll_tasks,
    _migrate_legacy_proofs,
    validate_resolution_evidence,
)
from proto.state import dedup_events
import proto.emit as emit_module
from proto.frontier import build_frontier
from proto.tap import classify_action, classify_observation, overlay_changed
from proto.js_tap import STATE_SNAPSHOT_JS, STATE_RESTORE_JS
from proto.probes import SEEDS
from proto.scope import normalize_route, find_page_for_url, page_scope_status, register_scope_candidate, is_jump_target
from proto.traverse import SAFE_CANCEL_TEXTS, settle_branch_lifecycle, is_branch_state, plan_branch_refs, build_branch_replay_path, replay_branch_path
import proto.traverse as traverse_module
from proto.scan import cmd_scope, snapshot_diff, scope_interactive_items
from proto.workflow import add_flow_step, register_flow, update_flow_step
from proto.render_md import _render_md


class ProtoExplorationTests(unittest.TestCase):
    def test_coverage_console_diagnostics_do_not_translate_saved_reports(self):
        st = _new_pstate()
        st['pages'].append({'name': 'Fixture Page', 'scope_status': 'pending'})
        artifact = build_coverage(st)
        console = build_coverage(st, console=True)
        self.assertIn('页面 Fixture Page 的语义范围尚待 LLM 判定', artifact['blocking_reasons'])
        self.assertIn('Page Fixture Page is awaiting a scope decision.', console['blocking_reasons'])
        self.assertEqual(console['ready_to_emit'], artifact['ready_to_emit'])
        self.assertEqual(console['pages'], artifact['pages'])

    def test_critical_flow_verified_requires_evidence_and_updates_flow_status(self):
        st = _new_pstate()
        flow, created = register_flow(st, "acceptance", "Fixture Flow", "synthetic source", page="Fixture Page",
                                      trigger_ref="p10", expected="dialog appears")
        self.assertTrue(created)
        self.assertEqual(flow["steps"][0]["status"], "planned")
        with self.assertRaisesRegex(ValueError, "actual observation in --observed"):
            update_flow_step(st, "acceptance", "step-1", "verified", evidence="event:e1")
        with self.assertRaisesRegex(ValueError, "requires --evidence"):
            update_flow_step(st, "acceptance", "step-1", "verified", observed="dialog visible")
        ensure_state(st, "s2", "Fixture Page", "u", status="scanned")
        st["events"].append({"event_id": "e1", "page": "Fixture Page"})
        step = update_flow_step(st, "acceptance", "step-1", "verified", evidence="event:e1,state:s2",
                                observed="dialog and options visible")
        self.assertEqual(step["evidence"], ["event:e1", "state:s2"])
        self.assertEqual(flow["status"], "verified")

    def test_verified_rejects_nonexistent_event_and_state_references(self):
        st = _new_pstate()
        register_flow(st, "flow-proof", "证据校验", "prototype.md")
        add_flow_step(st, "flow-proof", "step-1", "核验结果")
        with self.assertRaisesRegex(ValueError, "event:invented"):
            update_flow_step(st, "flow-proof", "step-1", "verified", evidence="event:invented",
                             observed="声称成功")

    def test_repeated_dialog_open_does_not_verify_distinct_business_result_step(self):
        st = _new_pstate()
        st["pages"] = [{"name": "P", "url": "u", "canonical_url": "u", "scope_status": "included",
                         "snapshot_file": __file__, "state_ids": ["s1"], "current_state_id": "s1"}]
        ensure_state(st, "s1", "P", "u", status="scanned", interactive_refs=[], covered_refs=[], uncovered_refs=[])
        st["events"].append({"event_id": "ev-dialog", "page": "P", "target": "Dialog", "action_taken": "overlay_open"})
        register_flow(st, "accept-flow", "Fixture Flow", "synthetic source A/B")
        add_flow_step(st, "accept-flow", "open-dialog", "Open dialog", page="P", expected="Dialog branch is visible")
        add_flow_step(st, "accept-flow", "accepted-result", "Observe resulting state and notice", page="P",
                      branch_key="accepted", expected="State changes and a notice appears")
        update_flow_step(st, "accept-flow", "open-dialog", "verified", evidence="event:ev-dialog",
                         observed="Dialog is visible with options and a cancel control")
        report = build_coverage(st)
        self.assertFalse(report["ready_to_emit"])
        self.assertEqual(report["totals"]["critical_flow_unverified_count"], 1)
        self.assertTrue(any("resulting state" in reason for reason in report["blocking_reasons"]))

    def test_coverage_rejects_verified_step_when_evidence_is_removed_or_observation_blank(self):
        st = _new_pstate()
        st["pages"] = [{"name": "P", "url": "u", "canonical_url": "u", "scope_status": "included",
                         "snapshot_file": __file__, "state_ids": ["s1"], "current_state_id": "s1"}]
        ensure_state(st, "s1", "P", "u", status="scanned", interactive_refs=[], covered_refs=[], uncovered_refs=[])
        register_flow(st, "audit-flow", "证据复核", "acceptance.md")
        add_flow_step(st, "audit-flow", "result", "观察业务结果", page="P")
        st["events"].append({"event_id": "ev-removed", "page": "P"})
        update_flow_step(st, "audit-flow", "result", "verified", evidence="event:ev-removed", observed="列表状态更新")
        st["events"] = []  # simulate stale/broken reference in persisted ledger
        report = build_coverage(st)
        self.assertFalse(report["ready_to_emit"])
        self.assertTrue(any("证据无效" in reason for reason in report["blocking_reasons"]))

    def test_critical_flow_blocked_and_unresolved_require_reason(self):
        st = _new_pstate()
        register_flow(st, "flow-a", "流程 A", "本地原型说明")
        add_flow_step(st, "flow-a", "step-1", "确认结果", page="P")
        for status in ("blocked", "unresolved", "not_applicable"):
            with self.assertRaisesRegex(ValueError, "requires --reason"):
                update_flow_step(st, "flow-a", "step-1", status)
        update_flow_step(st, "flow-a", "step-1", "blocked", reason="提交属于未授权写操作")
        self.assertEqual(st["critical_flows"][0]["steps"][0]["reason"], "提交属于未授权写操作")
        self.assertEqual(st["critical_flows"][0]["status"], "blocked")

    def test_critical_flow_blocks_coverage_until_evidenced(self):
        st = _new_pstate()
        st["pages"] = [{"name": "P", "url": "u", "canonical_url": "u", "scope_status": "included",
                         "scope_decision_evidence":{"kind":"explicit_scope_decision"},
                         "snapshot_file": __file__, "state_ids": ["s1"], "current_state_id": "s1"}]
        ensure_state(st, "s1", "P", "u", status="scanned", interactive_refs=[], covered_refs=[], uncovered_refs=[])
        register_flow(st, "flow-a", "Fixture Flow", "synthetic source")
        add_flow_step(st, "flow-a", "step-1", "观察动作后结果", page="P")
        report = build_coverage(st)
        self.assertFalse(report["ready_to_emit"])
        self.assertEqual(report["totals"]["critical_flow_unverified_count"], 1)
        self.assertTrue(any("Fixture Flow" in reason for reason in report["blocking_reasons"]))
        st["events"].append({"event_id": "e1", "page": "P"})
        update_flow_step(st, "flow-a", "step-1", "verified", evidence="event:e1",
                         observed="后继状态与预期一致")
        report = build_coverage(st)
        self.assertTrue(report["ready_to_emit"])
        self.assertEqual(report["totals"]["critical_flow_unverified_count"], 0)

    def test_frontier_exposes_unscanned_post_action_state_and_critical_flows(self):
        st = _new_pstate()
        st["pages"] = [{"name": "P", "url": "u", "canonical_url": "u", "scope_status": "included",
                         "state_ids": ["s1", "s2"], "current_state_id": "s1"}]
        ensure_state(st, "s1", "P", "u", status="scanned", interactive_refs=[], covered_refs=[], uncovered_refs=[])
        ensure_state(st, "s2", "P", "u2", status="discovered", discovered_refs=["p2"],
                     discovery_source={"parent_state": "s1", "trigger_ref": "p1"})
        register_flow(st, "flow-a", "Fixture Flow", "synthetic source", page="P", trigger_ref="p1")
        frontier = build_frontier(st)
        self.assertEqual(frontier["post_action_scans_required"][0]["state_id"], "s2")
        self.assertEqual(frontier["critical_flows"][0]["flow_id"], "flow-a")

    def test_render_md_counts_new_event_schema_and_current_snapshot_refs(self):
        snap = {
            "meta": {"title": "Page", "viewport": [1280, 720]},
            "interactive": [{"ref": "p1"}, {"ref": "p2"}, {"ref": "p3"}],
            "forms": [{"label": "Name", "type": "text"}],
            "tables": [{"kind": "vxe", "rowCount": 4, "columns": [{"title": "A"}]}],
            "paginations": [{"count": 2, "controlRefs": ["p2", "p3"]}],
            "overlays": [], "containers": [], "stickies": [], "texts": [],
            "layout": {"t": "body", "ch": []}, "tokens": {}, "excluded": [{"text": str(i)} for i in range(10)]}
        state = {"interactive_refs": ["p1", "p2", "p3"], "covered_refs": ["p1"],
                 "uncovered_refs": ["p3"], "unreachable_refs": [{"ref": "p2", "reason": "not reproducible"}]}
        st = {"states": {"s1": state}, "pages": [{"name": "Page", "url": "u"}]}
        pg = {"name": "Page", "url": "u", "current_state_id": "s1"}
        events = [{"ref": "p1", "action": "click", "action_taken": "overlay_open", "outcome": "changed", "semantic_domains": ["overlay"]},
                  {"ref": "old-ref", "action": "click", "action_taken": "none", "outcome": "no-change"}]
        md = _render_md("Page", pg, snap, events, [], st)
        self.assertIn("当前快照采集：表单控件/组 1 项；表格 1 个；未分类控件簇 1 个；当前可见浮层 0 个", md)
        self.assertIn("当前快照交互 ref：3 个；有操作记录 1 个；有变化证据 1 个；待处理 1 个；标记不可达 1 个", md)
        self.assertIn("当前 DOM 可见 4 行 × 1 列", md)
        self.assertIn("本页命中 10 处（以下最多展示 8 处）", md)
        self.assertIn("本页状态机事件 2 条（2 个不同 ref；其中 1 个 ref 有变化证据）", md)
        self.assertIn("观察分类: overlay_open", md)
        self.assertIn("结果: 观察到变化", md)

    def test_snapshot_diff_reports_structural_changes_without_semantic_inference(self):
        before = {
            "meta": {"url": "/items", "title": "Items"},
            "interactive": [{"ref": "p1", "text": "Open", "disabled": False},
                            {"ref": "p2", "text": "Delete", "disabled": False}],
            "forms": [{"path": "form/input", "label": "Name", "type": "text", "value": ""}],
            "overlays": [], "tables": []}
        after = {
            "meta": {"url": "/items", "title": "Items"},
            "interactive": [{"ref": "p1", "text": "Open", "disabled": False},
                            {"ref": "p2", "text": "Delete", "disabled": True},
                            {"ref": "p3", "text": "Close", "disabled": False}],
            "forms": [{"path": "form/input", "label": "Name", "type": "text", "value": "Ada"}],
            "overlays": [{"kind": "dialog", "title": "Details", "text": "Read-only"}],
            "tables": []}
        diff = snapshot_diff(before, after)
        self.assertTrue(diff["changed"])
        self.assertEqual([x["ref"] for x in diff["interactive"]["added"]], ["p3"])
        self.assertEqual(diff["interactive"]["changed"][0]["key"], "p2")
        self.assertEqual(diff["forms"]["changed"][0]["changes"]["value"],
                         {"before": "", "after": "Ada"})
        self.assertEqual(diff["overlays"]["added"][0]["title"], "Details")
        self.assertNotIn("meaning", diff)

    def test_snapshot_diff_marks_identical_snapshots_unchanged(self):
        snapshot = {"meta": {"url": "/a", "title": "A"}, "interactive": [],
                    "forms": [], "overlays": [], "tables": []}
        diff = snapshot_diff(snapshot, snapshot)
        self.assertFalse(diff["changed"])

    def test_llm_scope_decision_updates_candidate_and_supersedes_excluded_tasks(self):
        st=_new_pstate()
        st["pages"]=[{"name":"Candidate","url":"u","canonical_url":"u","observed_url":"u","scope_status":"pending","scope_reason":"needs LLM","state_ids":[]}]
        ensure_state(st,"s1","Candidate","u",status="scanned",interactive_refs=["p1"],covered_refs=[],uncovered_refs=["p1"])
        enqueue_exploration(st,"tap","Candidate","s1",{"ref":"p1","text":"Action"},"pending")
        task_id=st["exploration_queue"][0]["task_id"]
        with mock.patch("proto.scan.load_pstate",return_value=st), mock.patch("proto.scan.save_pstate"), mock.patch("proto.scan.write_coverage"):
            with contextlib.redirect_stdout(io.StringIO()):
                cmd_scope(SimpleNamespace(session="s",page="Candidate",scope_status="included",scope_reason="user semantic scope"))
        self.assertEqual(st["pages"][0]["scope_status"],"included")
        self.assertEqual(st["states"]["s1"]["uncovered_refs"],["p1"])
        with mock.patch("proto.scan.load_pstate",return_value=st), mock.patch("proto.scan.save_pstate"), mock.patch("proto.scan.write_coverage"):
            with contextlib.redirect_stdout(io.StringIO()):
                cmd_scope(SimpleNamespace(session="s",page="Candidate",scope_status="excluded",scope_reason="outside declared range"))
        self.assertEqual(st["pages"][0]["scope_status"],"excluded")
        self.assertEqual(st["exploration_queue"][0]["status"],"superseded")
        self.assertEqual(st["exploration_queue"][0]["task_id"],task_id)

    def test_scope_status_does_not_use_project_route_names(self):
        pages=[{"name":"Section A","canonical_url":"http://x/app#/alpha","scope_status":"included"},
               {"name":"Section B","canonical_url":"http://x/app#/beta","scope_status":"excluded"}]
        self.assertEqual(find_page_for_url(pages,"http://x/app#/alpha",exact=True)["name"],"Section A")
        self.assertEqual(page_scope_status(find_page_for_url(pages,"http://x/app#/beta")),"excluded")
        st={"pages":pages}
        candidate,created=register_scope_candidate(st,"http://x/app#/new-detail/42","Detail","Section A","p9",{"href":"#/new-detail/42"})
        self.assertTrue(created)
        self.assertEqual(candidate["scope_status"],"pending")
        self.assertFalse(register_scope_candidate(st,"http://x/app#/new-detail/42")[1])
        self.assertEqual(len(st["pages"]),3)

    def test_semantic_scope_registry_uses_registered_pages_not_route_enumeration(self):
        pages=[{"name":"Page A","canonical_url":"http://x/app#/a","scope_status":"included"},
               {"name":"Page B","canonical_url":"http://x/app#/b","scope_status":"excluded"}]
        self.assertEqual(normalize_route("http://x/app#/a?tab=2"),"/a")
        self.assertEqual(find_page_for_url(pages,"http://x/app#/a",exact=True)["name"],"Page A")
        self.assertEqual(page_scope_status(find_page_for_url(pages,"http://x/app#/b")),"excluded")
        st={"pages":pages}
        candidate,created=register_scope_candidate(st,"http://x/app#/new","New title","Page A","p9",{"target_text":"Details"})
        self.assertTrue(created)
        self.assertEqual(candidate["scope_status"],"pending")
        self.assertFalse(register_scope_candidate(st,"http://x/app#/new")[1])
        self.assertEqual(len(st["pages"]),3)

    def test_coverage_blocks_pending_scope_and_excludes_excluded_pages(self):
        st=_new_pstate()
        st["pages"]=[
            {"name":"Included","url":"u1","canonical_url":"u1","scope_status":"included","snapshot_file":__file__,"state_ids":[]},
            {"name":"Pending","url":"u2","canonical_url":"u2","scope_status":"pending","scope_reason":"await LLM","snapshot_file":__file__,"state_ids":[]},
            {"name":"Excluded","url":"u3","canonical_url":"u3","scope_status":"excluded","scope_reason":"out of scope","snapshot_file":__file__,"state_ids":[]},
        ]
        report=build_coverage(st)
        self.assertEqual([p["page"] for p in report["pages"]],["Included","Pending"])
        self.assertEqual(report["scope_pending_pages"][0]["page"],"Pending")
        self.assertEqual(report["scope_excluded_pages"][0]["page"],"Excluded")
        self.assertFalse(report["ready_to_emit"])

    def test_framework_probe_is_passive_hint_not_gate(self):
        probe=next(x for x in SEEDS if x["name"]=="framework-hints")
        self.assertIn("authoritative:false",probe["code"])
        self.assertIn("probe selection only",probe["code"])
        self.assertIn("任意页面",probe["match"])

    def test_state_id_is_stable_and_state_sensitive(self):
        snap = {
            "meta": {"url": "http://demo/page"},
            "breadcrumb": "Home > Demo",
            "forms": [{"label": "Keyword", "value": ""}],
            "paginations": [{"kind": "el", "pages": [{"n": "1", "active": True}]}],
            "tables": [],
            "overlays": [],
        }
        first = make_state_id("Demo", "http://demo/page", snap)
        same = make_state_id("Demo", "http://demo/page", snap)
        changed = dict(snap, forms=[{"label": "Keyword", "value": "abc"}])
        other = make_state_id("Demo", "http://demo/page", changed)
        self.assertEqual(first, same)
        self.assertNotEqual(first, other)

    def test_jump_target_is_separate_from_included_scope(self):
        st=_new_pstate()
        st["pages"]=[
            {"name":"Included","url":"u1","canonical_url":"u1","scope_status":"included","snapshot_file":__file__,"state_ids":[]},
            {"name":"Jumped","url":"u2","canonical_url":"u2","scope_status":"jump_target","scope_reason":"from included page","snapshot_file":__file__,"state_ids":[]},
            {"name":"Excluded","url":"u3","canonical_url":"u3","scope_status":"excluded","scope_reason":"out","snapshot_file":__file__,"state_ids":[]},
        ]
        report=build_coverage(st)
        self.assertEqual(report["totals"]["included_page_count"],1)
        self.assertEqual(report["totals"]["jump_target_page_count"],1)
        self.assertEqual([p["page"] for p in report["scope_jump_pages"]],["Jumped"])
        self.assertTrue(is_jump_target(st["pages"][1]))

    def test_branch_lifecycle_scans_before_closing(self):
        calls=[]
        def scan():
            calls.append("scan"); return True
        def close_panel():
            calls.append("panel"); return "toggled-closed"
        def close_overlay():
            calls.append("overlay"); return "cancelled"
        def close_floaters():
            calls.append("floaters")
        info={"branch_exposed":True,"panel":{"kind":"option-list"},"overlay":{"kind":"dialog"}}
        result=settle_branch_lifecycle(info,False,scan,close_panel,close_overlay,close_floaters)
        self.assertEqual(calls,["scan","panel","overlay","floaters"])
        self.assertTrue(result["scanned"])
        self.assertEqual(result["panel_closed"],"toggled-closed")
        self.assertEqual(result["overlay_closed"],"cancelled")

    def test_branch_lifecycle_respects_no_revert(self):
        calls=[]
        result=settle_branch_lifecycle(
            {"branch_exposed":True,"panel":{"kind":"panel"},"overlay":{"kind":"dialog"}},True,
            lambda: calls.append("scan") or True,
            lambda: calls.append("panel") or "closed",
            lambda: calls.append("overlay") or "cancelled",
            lambda: calls.append("floaters"))
        self.assertEqual(calls,[])
        self.assertEqual(result["reason"],"--no-revert")
        self.assertFalse(result["scanned"])

    def test_branch_lifecycle_cleanup_errors_do_not_block_later_steps(self):
        calls=[]
        def scan():
            calls.append("scan"); raise RuntimeError("scan failed")
        def close_panel():
            calls.append("panel"); raise RuntimeError("panel failed")
        def close_overlay():
            calls.append("overlay"); raise RuntimeError("overlay failed")
        def close_floaters():
            calls.append("floaters"); raise RuntimeError("floaters failed")
        result=settle_branch_lifecycle(
            {"branch_exposed":True,"panel":{"kind":"panel"},"overlay":{"kind":"dialog"}},False,
            scan,close_panel,close_overlay,close_floaters)
        self.assertEqual(calls,["scan","panel","overlay","floaters"])
        self.assertIn("scan failed",result["scan_error"])
        self.assertEqual(result["panel_closed"],"close-error")
        self.assertEqual(result["overlay_closed"],"close-error")
        self.assertIn("floaters failed",result["floater_error"])

    def test_branch_state_detection_and_ref_plan(self):
        state={
            "discovery_source":{"trigger_ref":"p9"},
            "overlay_count":1,
            "covered_refs":["p2"],
            "uncovered_refs":["p1","p2","p3","p9","p4"],
            "interactive_items":[
                {"ref":"p1","text":"Edit"},
                {"ref":"p2","text":"Covered"},
                {"ref":"p3","text":"Cancel"},
                {"ref":"p9","text":"Open"},
                {"ref":"p4","text":"Save"},
            ],
        }
        self.assertTrue(is_branch_state(state))
        self.assertFalse(is_branch_state({"discovery_source":{"trigger_ref":"p9"}}))
        self.assertEqual(plan_branch_refs(state,"p9"),["p1","p4","p3","p9"])

    def test_nested_occupied_branch_has_root_to_leaf_replay_path(self):
        st=_new_pstate()
        ensure_state(st,"root","P","u",status="scanned",interactive_refs=["p10"],interactive_items=[{"ref":"p10"}])
        ensure_state(st,"filter-open","P","u",status="scanned",interactive_refs=["p10","p20"],interactive_items=[{"ref":"p10"},{"ref":"p20"}],
                     discovery_source={"source_scan_state_id":"root","parent_state":"obs-root","trigger_ref":"p10"},
                     parent_state="obs-root",overlay={"kind":"panel"})
        ensure_state(st,"occupied","P","u",status="scanned",interactive_refs=["p10","p20","p30"],interactive_items=[{"ref":"p10"},{"ref":"p20"},{"ref":"p30"}],
                     discovery_source={"source_scan_state_id":"filter-open","parent_state":"obs-filter","trigger_ref":"p20"},
                     parent_state="obs-filter",overlay={"kind":"dialog","title":"Occupied"})
        st["events"]=[
            {"event_id":"ev-filter","page":"P","ref":"p10","status":"tapped","parent_state":"obs-root","source_scan_state_id":"root","state_id":"filter-open"},
            {"event_id":"ev-occupied","page":"P","ref":"p20","status":"tapped","parent_state":"obs-filter","source_scan_state_id":"filter-open","state_id":"occupied"},
        ]
        path,error=build_branch_replay_path(st,"P","occupied")
        self.assertEqual(error,"")
        self.assertEqual([(x["parent_state_id"],x["trigger_ref"],x["state_id"]) for x in path],
                         [("root","p10","filter-open"),("filter-open","p20","occupied")])

    def test_nested_branch_replay_executes_each_trigger_and_verifies_each_state(self):
        path=[{"parent_state_id":"root","trigger_ref":"p10","state_id":"filter-open"},
              {"parent_state_id":"filter-open","trigger_ref":"p20","state_id":"occupied"}]
        taps=[]
        states=iter(["filter-open","occupied"])
        current,error=replay_branch_path(path,"root",lambda ref:(taps.append(ref) or {"route_changed":False}),lambda:next(states))
        self.assertIsNone(error)
        self.assertEqual(current,"occupied")
        self.assertEqual(taps,[10,20])

    def test_nested_branch_replay_stops_on_wrong_intermediate_state(self):
        path=[{"parent_state_id":"root","trigger_ref":"p10","state_id":"filter-open"},
              {"parent_state_id":"filter-open","trigger_ref":"p20","state_id":"occupied"}]
        taps=[]
        current,error=replay_branch_path(path,"root",lambda ref:(taps.append(ref) or {"route_changed":False}),lambda:"other")
        self.assertIsNone(current)
        self.assertEqual(taps,[10])
        self.assertEqual(error["failed_edge"],path[0])
        self.assertEqual(error["observed_state_id"],"other")

    def test_nested_branch_replay_stops_on_failed_trigger(self):
        path=[{"parent_state_id":"root","trigger_ref":"p10","state_id":"filter-open"}]
        current,error=replay_branch_path(path,"root",lambda ref:None,lambda:"filter-open")
        self.assertIsNone(current)
        self.assertIn("trigger tap failed",error["reason"])

    def test_nested_branch_without_recorded_parent_edge_is_unreachable(self):
        st=_new_pstate()
        ensure_state(st,"root","P","u",status="scanned",interactive_refs=["p10"])
        ensure_state(st,"occupied","P","u",status="scanned",interactive_refs=["p30"],
                     discovery_source={"source_scan_state_id":"root","parent_state":"obs-root","trigger_ref":"p20"},
                     parent_state="obs-root",overlay={"kind":"dialog","title":"Occupied"})
        st["events"]=[{"event_id":"ev-other","page":"P","ref":"p20","status":"tapped",
                       "parent_state":"wrong-parent","source_scan_state_id":"root","state_id":"occupied"}]
        path,error=build_branch_replay_path(st,"P","occupied")
        self.assertIsNone(path)
        self.assertIn("was not registered",error)

    def test_branch_replay_path_rejects_wrong_page_and_cycle(self):
        st=_new_pstate()
        ensure_state(st,"root","P","u",status="scanned",interactive_refs=["p1"])
        ensure_state(st,"child","P","u",status="scanned",interactive_refs=["p2"],
                     discovery_source={"source_scan_state_id":"root","trigger_ref":"p1"},parent_state="root")
        st["events"]=[{"event_id":"e1","page":"P","ref":"p1","status":"tapped","parent_state":"root",
                        "source_scan_state_id":"root","state_id":"child"}]
        path,error=build_branch_replay_path(st,"OtherPage","child")
        self.assertIsNone(path)
        self.assertIn("another page",error)
        st["states"]["root"].update(interactive_refs=["p1","p2"],
                                     discovery_source={"source_scan_state_id":"child","trigger_ref":"p2"},
                                     parent_state="child")
        st["events"].append({"event_id":"e2","page":"P","ref":"p2","status":"tapped",
                             "parent_state":"child","source_scan_state_id":"child","state_id":"root"})
        path,error=build_branch_replay_path(st,"P","child")
        self.assertIsNone(path)
        self.assertIn("cycle",error)

    def test_frontier_surfaces_branch_and_page_candidates_without_action(self):
        st=_new_pstate()
        st["pages"]=[
            {"name":"Page","url":"u1","canonical_url":"u1","scope_status":"included",
             "scope_decision_evidence":{"kind":"explicit_scope_decision"},
             "snapshot_file":__file__,"state_ids":["base","branch"],"current_state_id":"base"},
            {"name":"Pending","url":"u2","canonical_url":"u2","scope_status":"pending",
             "scope_reason":"need LLM decision","state_ids":[]},
            {"name":"Excluded","url":"u3","canonical_url":"u3","scope_status":"excluded","state_ids":[]},
        ]
        ensure_state(st,"base","Page","u1",status="scanned",interactive_refs=["p1"],
                     interactive_items=[{"ref":"p1","text":"Query","tag":"button"}],
                     covered_refs=[],uncovered_refs=["p1"])
        ensure_state(st,"branch","Page","u1",status="scanned",interactive_refs=["p1","p2","p3"],
                     interactive_items=[
                         {"ref":"p1","text":"Query","tag":"button"},
                         {"ref":"p2","text":"Option A","tag":"li"},
                         {"ref":"p3","text":"Cancel","tag":"button"},
                     ],
                     covered_refs=[],uncovered_refs=["p1","p2","p3"],
                     overlay_count=1,
                     discovery_source={"parent_state":"base","trigger_ref":"p1"})
        enqueue_exploration(st,"tap","Page","branch",{"ref":"p2","text":"Option A"},"pending")
        enqueue_exploration(st,"control_group","Page","branch",{"index":0,"control_refs":["p2"]},"unknown group")
        enqueue_exploration(st,"scroll","Page",None,{"ref":"scroll1"},"scroll pending")
        st["states"]["branch"]["branch_revisit"]={"processed_refs":["p2"]}
        report=build_frontier(st)
        self.assertEqual(report["totals"]["page_count"],1)
        self.assertEqual(report["totals"]["branch_state_count"],1)
        page=report["pages"][0]
        kinds={x["kind"]:x for x in page["states"]}
        self.assertIn("branch_state",kinds)
        self.assertIn("page_state",kinds)
        branch=kinds["branch_state"]
        self.assertEqual(branch["discovery_source"]["trigger_ref"],"p1")
        self.assertEqual(branch["trigger_ref"],"p1")
        self.assertEqual(branch["trigger_item"]["text"],"Query")
        self.assertEqual([x["ref"] for x in branch["pending_refs"]],["p2","p3","p1"])
        self.assertTrue(next(x for x in branch["pending_refs"] if x["ref"]=="p2")["attempted"])
        task_kinds={t["kind"] for x in page["states"] for t in x["pending_tasks"]}
        self.assertIn("control_group",task_kinds)
        self.assertIn("scroll",task_kinds)
        self.assertEqual(report["scope_candidates"][0]["page"],"Pending")
        self.assertFalse(any(p["page"]=="Excluded" for p in report["pages"]))

    def test_branch_scan_scope_counts_new_and_overlay_refs_not_background_refs(self):
        st=_new_pstate()
        ensure_state(st,"base","P","u",status="scanned",interactive_refs=["p1","p2","p3"],
                     interactive_items=[{"ref":"p1"},{"ref":"p2"},{"ref":"p3"}])
        ensure_state(st,"branch","P","u",status="discovered",
                     discovery_source={"source_scan_state_id":"base","parent_state":"observed","trigger_ref":"p2"})
        items=[{"ref":"p1","text":"Background search"},{"ref":"p2","text":"Open dialog"},
               {"ref":"p3","text":"Background refresh"},{"ref":"p4","text":"New result"},
               {"ref":"p5","text":"Dialog save"}]
        scoped, meta=scope_interactive_items(st,"branch",items,[{"ref":"p99","interactive_refs":["p2","p5"]}])
        self.assertEqual([x["ref"] for x in scoped],["p4","p5"])
        self.assertEqual(meta["parent_state_id"],"base")
        self.assertEqual(meta["trigger_ref"],"p2")
        self.assertEqual(meta["background_refs_suppressed"],3)

    def test_base_scan_keeps_all_observed_interactive_refs(self):
        st=_new_pstate()
        items=[{"ref":"p1"},{"ref":"p2"}]
        scoped, meta=scope_interactive_items(st,"base",items,[])
        self.assertEqual(scoped,items)
        self.assertIsNone(meta)

    def test_branch_scan_ledger_totals_only_scoped_refs(self):
        from proto.scan import scope_interactive_items
        from proto.state import ensure_state, enqueue_exploration
        st=_new_pstate()
        parent=ensure_state(st,"base","P","u",status="scanned",interactive_refs=["p1","p2","p3"],
                            interactive_items=[{"ref":"p1"},{"ref":"p2"},{"ref":"p3"}],
                            covered_refs=[],uncovered_refs=["p1","p2","p3"])
        ensure_state(st,"branch","P","u",status="discovered",
                     discovery_source={"source_scan_state_id":"base","trigger_ref":"p2"},
                     overlay={"kind":"dialog"})
        observed=[{"ref":"p1","text":"background"},{"ref":"p2","text":"trigger"},
                  {"ref":"p3","text":"toolbar"},{"ref":"p4","text":"new dialog option"}]
        scoped,meta=scope_interactive_items(st,"branch",observed,[{"interactive_refs":["p2","p4"]}])
        branch=st["states"]["branch"]
        branch.update(status="scanned",interactive_refs=[x["ref"] for x in scoped],interactive_items=scoped,
                      observed_interactive_refs=[x["ref"] for x in observed],ref_scope=meta,
                      covered_refs=[],uncovered_refs=[x["ref"] for x in scoped])
        for item in scoped:
            enqueue_exploration(st,"tap","P","branch",item,"branch ref")
        self.assertEqual(parent["interactive_refs"],["p1","p2","p3"])
        self.assertEqual(branch["observed_interactive_refs"],["p1","p2","p3","p4"])
        self.assertEqual(branch["interactive_refs"],["p4"])
        self.assertEqual(branch["uncovered_refs"],["p4"])
        self.assertEqual([q["target"]["ref"] for q in st["exploration_queue"]],["p4"])
        self.assertEqual(meta["background_refs_suppressed"],3)

    def test_chrome_href_scope_candidate_stays_pending_until_explicit_decision(self):
        st = _new_pstate()
        st["pages"] = [{"name":"Business", "url":"http://x/#/business", "canonical_url":"http://x/#/business",
                         "scope_status":"included", "scope_decision_evidence":{"kind":"explicit_scope_decision"}}]
        candidate, created = register_scope_candidate(
            st, "http://x/#/other-page", source_page="Business", source_ref="p1",
            evidence={"target_text":"Status Notice", "href":"#/other-page", "kind":"anchor-link"})
        self.assertTrue(created)
        self.assertEqual(candidate["scope_status"], "pending")
        self.assertEqual(candidate["scope_source"]["evidence"]["href"], "#/other-page")
        self.assertNotEqual(candidate["scope_status"], "jump_target")

    def test_auto_tap_eligibility_includes_submit_and_confirmation_but_not_unknown(self):
        from proto.traverse import AUTO_TAP_ACTION_CLASSES
        self.assertIn("confirmation_candidate", AUTO_TAP_ACTION_CLASSES)
        self.assertIn("submit_candidate", AUTO_TAP_ACTION_CLASSES)
        self.assertNotIn("unknown-effect", AUTO_TAP_ACTION_CLASSES)
        from proto.js_scan import SCAN_JS
        self.assertIn("confirmation_candidate", SCAN_JS)
        self.assertIn("[role=alertdialog]", SCAN_JS)
        self.assertIn(".el-message-box", SCAN_JS)
        self.assertIn("[data-confirmation]", SCAN_JS)
        self.assertNotIn("[role=dialog],[aria-modal=true],dialog,.el-message-box", SCAN_JS)

    def test_find_ref_marks_positive_dialog_button_as_confirmation_candidate(self):
        from proto.js_tap import FIND_REF_JS
        self.assertIn("confirmation_candidate", FIND_REF_JS)
        self.assertIn("cancelAction", FIND_REF_JS)
        self.assertIn("[data-confirmation]", FIND_REF_JS)
        self.assertNotIn("[role=dialog],[aria-modal=true],dialog,.el-message-box", FIND_REF_JS)

    def test_confirmation_event_retains_prompt_and_result_state(self):
        st=_new_pstate()
        ensure_state(st,"s1","P","u",status="scanned",interactive_refs=["p1"],covered_refs=[],uncovered_refs=["p1"])
        enqueue_exploration(st,"tap","P","s1",{"ref":"p1"},"confirm action")
        event={"event_id":"confirm-1","page":"P","ref":"p1","parent_state":"s1","source_scan_state_id":"s1",
               "status":"tapped","confirmation_overlay":{"kind":"dialog","title":"Confirm","text":"Apply changes?",
                 "buttons":[{"text":"Cancel"},{"text":"Apply"}]},
               "confirmation_result":{"clicked":True,"text":"Apply","source":"scanned confirmation_candidate"},
               "confirmation_result_state_id":"s2","state_id":"s2","branch_exposed":True}
        ensure_state(st,"s2","P","u",status="observed",signature={"textHead":"result"})
        st["events"].append(event)
        record_tap_task_completion(st,event)
        self.assertEqual(st["exploration_queue"][0]["status"],"completed")
        self.assertEqual(event["confirmation_overlay"]["title"],"Confirm")
        self.assertEqual(event["confirmation_result_state_id"],"s2")
        self.assertIn("confirmation_overlay", inspect.getsource(emit_module.cmd_emit))
        self.assertIn("确认结果", inspect.getsource(emit_module.cmd_emit))

    def test_scanner_action_classifies_semantic_and_unknown_controls(self):
        from proto.js_scan import SCAN_JS
        self.assertIn("action_class:actionPrimitive", SCAN_JS)
        self.assertIn("submitAction", SCAN_JS)
        self.assertIn("'submit_candidate'", SCAN_JS)
        self.assertIn("'unknown-effect'", SCAN_JS)
        self.assertIn("'navigation_candidate'", SCAN_JS)

    def test_traverse_default_scans_frontier_without_tapping(self):
        url="http://x/app#/page"
        st=_new_pstate()
        st["pages"]=[{"name":"P","canonical_url":url,"url":url,"scope_status":"included","state_ids":[]}]
        fake_page=SimpleNamespace(url=url,context=SimpleNamespace(pages=[]),evaluate=lambda *a,**k: None,wait_for_timeout=lambda *a,**k: None)
        fake_browser=SimpleNamespace()
        fake_driver=SimpleNamespace()
        args=SimpleNamespace(session="fixture",tab=None,budget_seconds=30,max_rounds=1,
                             pages=None,auto_tap=False,auto_branch=False)
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(traverse_module,"load_pstate",return_value=st))
            stack.enter_context(mock.patch.object(traverse_module,"connect",return_value=(fake_driver,fake_browser,fake_page,[],None,None)))
            stack.enter_context(mock.patch.object(traverse_module,"require_session_page",return_value=url))
            stack.enter_context(mock.patch.object(traverse_module,"disconnect"))
            stack.enter_context(mock.patch.object(traverse_module,"save_pstate"))
            scan=stack.enter_context(mock.patch.object(traverse_module,"scan_core"))
            tap=stack.enter_context(mock.patch.object(traverse_module,"tap_core"))
            with contextlib.redirect_stdout(io.StringIO()) as stdout:
                traverse_module.cmd_traverse(args)
        scan.assert_called_once()
        tap.assert_not_called()
        self.assertIn("TRAVERSE-SCAN-ONLY",stdout.getvalue())
        self.assertIn("[FRONTIER]",stdout.getvalue())

    def test_state_id_ignores_visual_noise_but_keeps_semantic_state(self):
        snap = {
            "meta": {"url": "http://demo/page"},
            "breadcrumb": "Home > Demo",
            "forms": [{"label": "Keyword", "value": ""}],
            "paginations": [{"page": 1}],
            "tables": [{"kind": "grid", "rowCount": 5, "columns": ["A", "B"]}],
            "overlays": [{"kind": "dialog", "title": "Editor", "width": "720px"}],
        }
        noisy_a = {"visibleNodeCount": 100, "visibleShape": "aaa", "scroll": "x", "stickies": "y", "bodyDigest": "z"}
        noisy_b = {"visibleNodeCount": 180, "visibleShape": "bbb", "scroll": "q", "stickies": "w", "bodyDigest": "k"}
        self.assertEqual(make_state_id("Demo", "http://demo/page", snap, noisy_a),
                         make_state_id("Demo", "http://demo/page", snap, noisy_b))
        semantic = dict(snap, overlays=[{"kind": "dialog", "title": "Other", "width": "720px"}])
        self.assertNotEqual(make_state_id("Demo", "http://demo/page", snap, noisy_a),
                            make_state_id("Demo", "http://demo/page", semantic, noisy_b))

    def test_structural_tasks_converge_across_states(self):
        st = _new_pstate()
        self.assertTrue(enqueue_exploration(st, "scroll", "P", "s1", {"ref": "c1", "axis": "y"}, "scroll pending"))
        self.assertFalse(enqueue_exploration(st, "scroll", "P", "s2", {"ref": "c1", "axis": "y"}, "same boundary"))
        self.assertEqual(len(st["exploration_queue"]), 1)
        self.assertEqual(st["exploration_queue"][0]["state_ids"], ["s1", "s2"])

    def test_observation_classifier_uses_evidence_not_button_text(self):
        target = {"tag": "button", "text": "Anything"}
        cases = [
            ({}, {"route_changed": True}, "navigation"),
            ({}, {"overlay": {"kind": "dialog"}}, "overlay_open"),
            ({}, {"panel": {"kind": "option-list"}}, "panel_open"),
            ({}, {"act": "fill"}, "form_input"),
            ({"formValues": "x"}, {}, "form_change"),
            ({"pagination": "x", "summary": "y"}, {}, "list_refresh"),
            ({"tableFirstRowDigest": "x"}, {}, "table_change"),
            ({"visibleShape": "x"}, {}, "structure_change"),
            ({"bodyDigest": "x"}, {}, "content_change"),
            ({}, {}, "none"),
        ]
        for zones, kwargs, expected in cases:
            action, evidence, domains = classify_observation(
                target, kwargs.get("act", "click"), kwargs.get("route_changed", False),
                kwargs.get("overlay"), kwargs.get("panel"), [], zones)
            self.assertEqual(action, expected)
            self.assertIsInstance(evidence, list)
            self.assertIsInstance(domains, list)

    def test_tap_task_identity_ignores_mutable_text_but_keeps_branch_state(self):
        st = _new_pstate()
        self.assertTrue(enqueue_exploration(st,"tap","P","s1",{"ref":"p77","text":"Old row value"},"pending"))
        self.assertFalse(enqueue_exploration(st,"tap","P","s1",{"ref":"p77","text":"New row value"},"same control"))
        self.assertTrue(enqueue_exploration(st,"tap","P","s2",{"ref":"p77","text":"New row value"},"other state"))
        self.assertEqual(len(st["exploration_queue"]),2)

    def test_truncated_rescan_does_not_supersede_refs_omitted_by_budget(self):
        st=_new_pstate()
        enqueue_exploration(st,"tap","P","s1",{"ref":"p9"},"pending")
        changed=reconcile_tap_tasks(st,"P","s1",[],scan_generation=2,complete=False)
        self.assertEqual(changed,0)
        self.assertEqual(st["exploration_queue"][0]["status"],"pending")

    def test_rescan_supersedes_only_missing_refs_in_same_state_and_reactivates_if_seen(self):
        st = _new_pstate()
        ensure_state(st,"s1","P","u",status="scanned",interactive_refs=["p1","p2"],covered_refs=[],uncovered_refs=["p1","p2"])
        enqueue_exploration(st,"tap","P","s1",{"ref":"p1","text":"A"},"pending")
        enqueue_exploration(st,"tap","P","s1",{"ref":"p2","text":"B"},"pending")
        enqueue_exploration(st,"tap","P","s2",{"ref":"p2","text":"B"},"other branch")
        changed=reconcile_tap_tasks(st,"P","s1",["p1"],scan_generation=2)
        self.assertEqual(changed,1)
        superseded=next(q for q in st["exploration_queue"] if q.get("state_id")=="s1" and q["target"]["ref"]=="p2")
        self.assertEqual(superseded["status"],"superseded")
        other=next(q for q in st["exploration_queue"] if q.get("state_id")=="s2")
        self.assertEqual(other["status"],"pending")
        self.assertFalse(enqueue_exploration(st,"tap","P","s1",{"ref":"p1","text":"updated"},"same candidate"))
        self.assertTrue(enqueue_exploration(st,"tap","P","s1",{"ref":"p2","text":"B"},"candidate returned"))
        self.assertEqual(superseded["status"],"pending")

    def test_exploration_queue_deduplicates_same_task_but_keeps_state_branches(self):
        st = _new_pstate()
        target = {"ref": "p4", "text": "Submit"}
        self.assertTrue(enqueue_exploration(st, "tap", "Demo", "state-a", target, "tap pending"))
        self.assertFalse(enqueue_exploration(st, "tap", "Demo", "state-a", target, "duplicate"))
        self.assertTrue(enqueue_exploration(st, "tap", "Demo", "state-b", target, "other branch"))
        self.assertEqual(len(st["exploration_queue"]), 2)
        self.assertTrue(st["exploration_queue"][0]["task_id"].startswith("task_"))

    def test_existing_unchanged_overlay_is_not_a_new_branch(self):
        existing={"kind":"dialog","title":"Persistent settings","text":"Settings","width":"400px","fieldLabels":[],"buttons":[{"text":"Close","primary":False,"el":"<button id=volatile-1>"}]}
        same={"kind":"dialog","title":"Persistent settings","text":"Settings","width":"400px","fieldLabels":[],"buttons":[{"text":"Close","primary":False,"el":"<button id=volatile-2>"}]}
        self.assertFalse(overlay_changed(existing,same))
        self.assertTrue(overlay_changed(existing,{"kind":"dialog","title":"New dialog","text":"New content"}))

    def test_button_label_does_not_determine_side_effect_class(self):
        self.assertEqual(classify_action({"text": "Submit", "tag": "button"}, "click"),
                         classify_action({"text": "Open", "tag": "button"}, "click"))
        self.assertEqual(classify_action({"text": "Save", "tag": "button"}, "click"), "unknown-effect")

    def test_resolve_requires_machine_verifiable_proof_not_free_text(self):
        st = _new_pstate()
        ensure_state(st, "s1", "Demo", "http://demo", status="scanned",
                     interactive_refs=["p2"], covered_refs=[], uncovered_refs=["p2"])
        enqueue_exploration(st, "tap", "Demo", "s1", {"ref": "p2"}, "tap pending")
        task = st["exploration_queue"][0]
        with self.assertRaisesRegex(ValueError, "结构化 --proof"):
            resolve_exploration(st, task["task_id"], "unreachable", "looks unavailable")
        with self.assertRaisesRegex(ValueError, "proof.kind"):
            resolve_exploration(st, task["task_id"], "unreachable", "reason", evidence={"kind":"narrative"})
        self.assertEqual(task["status"], "pending")
        self.assertEqual(st["states"]["s1"]["uncovered_refs"], ["p2"])

    def test_successful_same_page_tap_event_is_required_for_completion(self):
        st = _new_pstate()
        ensure_state(st, "s1", "Demo", "http://demo", status="scanned",
                     interactive_refs=["p2"], covered_refs=[], uncovered_refs=["p2"])
        enqueue_exploration(st, "tap", "Demo", "s1", {"ref": "p2"}, "tap pending")
        task = st["exploration_queue"][0]
        st["events"].append({"event_id":"ev-failed", "page":"Demo", "ref":"p2", "parent_state":"s1", "source_scan_state_id":"s1", "status":"action_failed"})
        with self.assertRaisesRegex(ValueError, "成功执行"):
            resolve_exploration(st, task["task_id"], "completed", evidence={"kind":"tap_event", "event_id":"ev-failed"})
        st["events"].append({"event_id":"ev-ok", "page":"Demo", "ref":"p2", "parent_state":"s1", "source_scan_state_id":"s1", "status":"tapped"})
        resolve_exploration(st, task["task_id"], "completed", evidence={"kind":"tap_event", "event_id":"ev-ok"})
        self.assertEqual(st["states"]["s1"]["covered_refs"], ["p2"])
        self.assertEqual(task["resolution_evidence"], {"kind":"tap_event", "event_id":"ev-ok"})

    def test_tap_completion_helper_does_not_resolve_other_page_or_state(self):
        st = _new_pstate()
        enqueue_exploration(st, "tap", "P", "s1", {"ref":"p1"}, "pending")
        enqueue_exploration(st, "tap", "P", "s2", {"ref":"p1"}, "other state")
        enqueue_exploration(st, "tap", "Q", "s1", {"ref":"p1"}, "other page")
        ensure_state(st,"s1","P","u",status="scanned",interactive_refs=["p1"])
        event = {"event_id":"ev1", "page":"P", "parent_state":"s1", "source_scan_state_id":"s1", "ref":"p1", "status":"tapped"}
        self.assertEqual(record_tap_task_completion(st, event), 1)
        statuses = {(x["page"], x["state_id"]):x["status"] for x in st["exploration_queue"]}
        self.assertEqual(statuses[("P","s1")], "completed")
        self.assertEqual(statuses[("P","s2")], "pending")
        self.assertEqual(statuses[("Q","s1")], "pending")

    def test_cross_page_same_ref_never_counts_as_coverage(self):
        st = _new_pstate()
        st["pages"] = [
            {"name":"A", "url":"ua", "canonical_url":"ua", "scope_status":"included",
             "scope_decision_evidence":{"kind":"explicit_scope_decision"}, "snapshot_file":__file__, "state_ids":["sa"], "current_state_id":"sa"},
            {"name":"B", "url":"ub", "canonical_url":"ub", "scope_status":"included",
             "scope_decision_evidence":{"kind":"explicit_scope_decision"}, "snapshot_file":__file__, "state_ids":["sb"], "current_state_id":"sb"},
        ]
        ensure_state(st,"sa","A","ua",status="scanned",interactive_refs=["p9"],covered_refs=["p9"],uncovered_refs=[])
        ensure_state(st,"sb","B","ub",status="scanned",interactive_refs=["p9"],covered_refs=[],uncovered_refs=["p9"])
        report = build_coverage(st)
        self.assertFalse(report["ready_to_emit"])
        self.assertEqual(report["totals"]["uncovered_ref_count"], 1)

    def test_branch_close_requires_scan_and_real_close_record(self):
        st=_new_pstate()
        ensure_state(st,"s1","P","u",status="scanned",interactive_refs=["p1"])
        ensure_state(st,"s2","P","u",status="scanned")
        enqueue_exploration(st,"tap","P","s1",{"ref":"p1"},"branch trigger")
        task=st["exploration_queue"][0]
        event={"event_id":"branch-1","page":"P","ref":"p1","parent_state":"s1","state_id":"s2",
               "status":"tapped","branch_cleanup":{"scanned":True,"panel_closed":"cancelled"}}
        st["events"].append(event)
        self.assertTrue(validate_resolution_evidence(st,task,"completed",{"kind":"branch_close","event_id":"branch-1"}))
        event["branch_cleanup"]={"scanned":True,"panel_closed":"close-failed"}
        with self.assertRaisesRegex(ValueError,"实际关闭"):
            validate_resolution_evidence(st,task,"completed",{"kind":"branch_close","event_id":"branch-1"})

    def test_scope_exclusion_requires_exact_scanned_href_and_explicit_decision(self):
        st = _new_pstate()
        st["pages"] = [{"name":"Source", "canonical_url":"u1", "url":"u1", "scope_status":"included",
                         "scope_decision_evidence":{"kind":"explicit_scope_decision"}},
                        {"name":"Excluded", "canonical_url":"u2", "url":"u2", "scope_status":"excluded",
                         "scope_decision_evidence":{"kind":"explicit_scope_decision", "reason":"out of scope"}}]
        ensure_state(st,"s1","Source","u1",status="scanned",interactive_refs=["p1"],
                     interactive_items=[{"ref":"p1","href":"u2"}],covered_refs=[],uncovered_refs=["p1"])
        enqueue_exploration(st,"tap","Source","s1",{"ref":"p1","href":"u2"},"pending")
        task=st["exploration_queue"][0]
        with self.assertRaisesRegex(ValueError,"结构化 --proof"):
            resolve_exploration(st,task["task_id"],"unreachable","looks out of scope")
        resolve_exploration(st,task["task_id"],"unreachable","explicit target exclusion",
            evidence={"kind":"scope_exclusion","target_page":"Excluded","href":"u2"})
        self.assertEqual(task["status"],"unreachable")
        report = build_coverage(st)
        self.assertFalse(any("终态任务" in reason for reason in report["blocking_reasons"]))

    def test_scope_exclusion_rejects_href_not_present_in_scan_evidence(self):
        st = _new_pstate()
        st["pages"] = [{"name":"Source", "canonical_url":"u1", "url":"u1", "scope_status":"included",
                         "scope_decision_evidence":{"kind":"explicit_scope_decision"}},
                        {"name":"Excluded", "canonical_url":"u2", "url":"u2", "scope_status":"excluded",
                         "scope_decision_evidence":{"kind":"explicit_scope_decision"}}]
        ensure_state(st,"s1","Source","u1",status="scanned",interactive_refs=["p1"],
                     interactive_items=[{"ref":"p1","href":"u3"}],covered_refs=[],uncovered_refs=["p1"])
        enqueue_exploration(st,"tap","Source","s1",{"ref":"p1","href":"u3"},"pending")
        with self.assertRaisesRegex(ValueError,"scan 快照记录的 href"):
            resolve_exploration(st,st["exploration_queue"][0]["task_id"],"unreachable",
                evidence={"kind":"scope_exclusion","target_page":"Excluded","href":"u2"})

    def test_scope_candidate_from_included_route_is_not_auto_promoted(self):
        st = _new_pstate()
        st["pages"] = [{"name":"In","canonical_url":"http://x/#/in","scope_status":"included",
                         "scope_decision_evidence":{"kind":"explicit_scope_decision"}}]
        candidate, created = register_scope_candidate(st, "http://x/#/out", source_page="In", source_ref="p1",
                                                       evidence={"href":"#/out","kind":"anchor-link"})
        self.assertTrue(created)
        self.assertEqual(candidate["scope_status"], "pending")

    def test_jump_target_requires_explicit_scope_decision_evidence(self):
        st = _new_pstate()
        st["pages"] = [{"name":"P","url":"u","canonical_url":"u","scope_status":"included",
                         "scope_decision_evidence":{"kind":"explicit_scope_decision"}},
                        {"name":"D","url":"d","canonical_url":"d","scope_status":"pending",
                         "scope_source":{"page":"P","ref":"p1","evidence":{"href":"#/d"}}}]
        with mock.patch("proto.scan.load_pstate", return_value=st), mock.patch("proto.scan.save_pstate"), mock.patch("proto.scan.write_coverage"):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                cmd_scope(SimpleNamespace(session="s", page="D", scope_status="jump_target", scope_reason="target is relevant"))
        self.assertEqual(st["pages"][1]["scope_status"], "jump_target")
        self.assertEqual(st["pages"][1]["scope_decision_evidence"]["kind"], "explicit_scope_decision")

    def test_scope_decision_requires_reason_and_does_not_auto_promote(self):
        st = _new_pstate()
        st["pages"] = [{"name":"P","url":"u","canonical_url":"u","scope_status":"included"},
                        {"name":"D","url":"d","canonical_url":"d","scope_status":"pending",
                         "scope_source":{"page":"P","ref":"p1","evidence":{"href":"#/d"}}}]
        with mock.patch("proto.scan.load_pstate", return_value=st), mock.patch("proto.scan.save_pstate"), mock.patch("proto.scan.write_coverage"):
            with contextlib.redirect_stdout(io.StringIO()):
                cmd_scope(SimpleNamespace(session="s",page="D",scope_status="jump_target",scope_reason=""))
        self.assertEqual(st["pages"][1]["scope_status"], "pending")
        candidate, _ = register_scope_candidate(st, "http://x/#/other", source_page="P", source_ref="p2",
                                               evidence={"href":"#/other"})
        self.assertEqual(candidate["scope_status"], "pending")

    def test_coverage_reports_superseded_separately_from_pending(self):
        st=_new_pstate()
        st["pages"]=[{"name":"P","url":"u","snapshot_file":__file__,"state_ids":["s1"],"current_state_id":"s1"}]
        ensure_state(st,"s1","P","u",status="scanned",interactive_refs=["p1"],covered_refs=["p1"],uncovered_refs=[])
        enqueue_exploration(st,"tap","P","s1",{"ref":"p9","text":"Stale"},"old candidate")
        task=st["exploration_queue"][0]
        reconcile_tap_tasks(st,"P","s1",["p1"],scan_generation=2)
        report=build_coverage(st)
        self.assertEqual(report["totals"]["pending_tasks"],0)
        self.assertEqual(report["totals"]["superseded_task_count"],1)
        self.assertEqual(len(report["superseded_tasks"]),1)
        with self.assertRaises(ValueError):
            resolve_exploration(st, task["task_id"], "completed", evidence={"kind":"tap_event", "event_id":"missing"})

    def test_coverage_revalidates_terminal_proof_instead_of_trusting_status(self):
        st = _new_pstate()
        st["pages"] = [{"name":"P", "url":"u", "canonical_url":"u", "scope_status":"included",
                         "scope_decision_evidence":{"kind":"explicit_scope_decision"}, "snapshot_file":__file__,
                         "state_ids":["s1"], "current_state_id":"s1"}]
        ensure_state(st,"s1","P","u",status="scanned",interactive_refs=[],covered_refs=[],uncovered_refs=[])
        enqueue_exploration(st,"tap","P","s1",{"ref":"p1"},"legacy bypass")
        task=st["exploration_queue"][0]
        task.update(status="unreachable", resolution_evidence={"kind":"scope_exclusion","target_page":"missing","href":"x"})
        report=build_coverage(st)
        self.assertFalse(report["ready_to_emit"])
        self.assertTrue(any("终态任务" in reason for reason in report["blocking_reasons"]))
        self.assertTrue(report["invalid_terminal_tasks"])

    def test_scroll_requires_bound_post_scroll_scan_before_terminal_completion(self):
        st=_new_pstate()
        ensure_state(st,"s1","P","u",status="scanned")
        enqueue_exploration(st,"scroll","P","s1",{"ref":"p3","index":0,"axis":"y"},"scroll pending")
        scroll=st["exploration_queue"][0]
        scroll.update(status="running",scroll_before={"top":0,"height":900},scroll_after={"top":300,"height":900},scroll_executed_at=10)
        enqueue_exploration(st,"scan_state","P","s1",{"url":"u","after_scroll":True,"scroll_task_id":scroll["task_id"]},"rescan after scroll")
        scan=next(q for q in st["exploration_queue"] if q["kind"]=="scan_state")
        ensure_state(st,"s2","P","u",status="scanned",scanned_at=11)
        self.assertEqual(complete_scan_task(st,"P","u","s2"),1)
        self.assertEqual(complete_scroll_tasks(st,"P","s2"),1)
        self.assertEqual(scroll["status"],"completed")
        self.assertEqual(scroll["resolution_evidence"],{"kind":"scroll_scan","state_id":"s2"})
        self.assertEqual(scan["resolution_evidence"],{"kind":"state_scan","state_id":"s2"})
        self.assertTrue(validate_resolution_evidence(st,scan,"completed",scan["resolution_evidence"]))
        self.assertTrue(validate_resolution_evidence(st,scroll,"completed",scroll["resolution_evidence"]))

    def test_scroll_followup_scan_is_bound_to_one_task_and_same_page(self):
        st=_new_pstate()
        enqueue_exploration(st,"scroll","P","s1",{"ref":"vxe-inner","index":0,"axis":"both"},"container A")
        first=st["exploration_queue"][0]
        first.update(status="running",scroll_before={"left":0,"top":0},scroll_after={"left":20,"top":30},scroll_executed_at=10)
        enqueue_exploration(st,"scroll","P","s1",{"ref":"vxe-fixed","index":1,"axis":"x"},"container B")
        second=next(q for q in st["exploration_queue"] if q.get("kind")=="scroll" and q is not first)
        second.update(status="running",scroll_before={"left":0},scroll_after={"left":40},scroll_executed_at=10)
        enqueue_exploration(st,"scan_state","P","s1",{"url":"u","after_scroll":True,"scroll_task_id":first["task_id"]},"rescan A")
        scan_a=next(q for q in st["exploration_queue"] if q.get("kind")=="scan_state")
        enqueue_exploration(st,"scan_state","P","s1",{"url":"u","after_scroll":True,"scroll_task_id":second["task_id"]},"rescan B")
        scan_b=next(q for q in st["exploration_queue"] if q.get("kind")=="scan_state" and q is not scan_a)
        ensure_state(st,"s2","P","u",status="scanned",scanned_at=11)
        self.assertEqual(complete_scan_task(st,"P","u","s2"),0)
        second["status"]="pending"
        scan_b["status"]="superseded"
        self.assertEqual(complete_scan_task(st,"P","u","s2"),1)
        self.assertEqual(scan_a["status"],"completed")
        self.assertEqual(scan_a["target"]["scroll_task_id"],first["task_id"])
        self.assertEqual(complete_scroll_tasks(st,"P","s2"),1)
        self.assertEqual(first["status"],"completed")
        self.assertEqual(second["status"],"pending")
        self.assertTrue(validate_resolution_evidence(st,scan_a,"completed",scan_a["resolution_evidence"]))
        self.assertTrue(validate_resolution_evidence(st,first,"completed",first["resolution_evidence"]))

    def test_scroll_selector_is_derived_from_stable_ref(self):
        from proto.scan import scroll_selector_for_task
        self.assertEqual(scroll_selector_for_task({"ref":"p123"}), '[data-proto-id="p123"]')
        with self.assertRaises(ValueError):
            scroll_selector_for_task({})

    def test_scroll_before_and_after_metrics_use_same_task_selector_and_axis(self):
        import inspect
        from proto.scan import cmd_scroll
        source=inspect.getsource(cmd_scroll)
        self.assertIn("before_scroll = page.evaluate", source)
        self.assertIn("[selector, axis]", source)
        self.assertIn("args.selector or (scroll_selector_for_task(target) if target_task else None)", source)
        self.assertIn("querySelectorAll(s)", source)

    def test_legacy_overlay_summary_is_reopened_for_a_fresh_scan(self):
        st=_new_pstate()
        ensure_state(st,"s1","P","u",status="scanned")
        st["exploration_queue"]=[{"task_id":"overlay-1","kind":"overlay","page":"P","state_id":"s1",
                                  "target":{"overlay_ref":"p4"},"status":"completed"}]
        _migrate_legacy_proofs(st, legacy_schema=True)
        task=st["exploration_queue"][0]
        self.assertEqual(task["kind"],"scan_state")
        self.assertEqual(task["status"],"pending")

    def test_unreachable_requires_disabled_failure_or_explicit_scope_evidence(self):
        st = _new_pstate()
        st["pages"] = [{"name": "Demo", "url": "u", "canonical_url": "u", "snapshot_file": __file__,
                         "scope_status": "included", "scope_decision_evidence":{"kind":"explicit_scope_decision"},
                         "state_ids": ["s1"], "current_state_id": "s1"}]
        ensure_state(st, "s1", "Demo", "u", status="scanned", interactive_refs=["p1"],
                     interactive_items=[{"ref":"p1","disabled":True}], covered_refs=[], uncovered_refs=["p1"])
        enqueue_exploration(st, "tap", "Demo", "s1", {"ref":"p1"}, "tap pending")
        task = st["exploration_queue"][0]
        with self.assertRaisesRegex(ValueError, "结构化 --proof"):
            resolve_exploration(st, task["task_id"], "unreachable", "could not click")
        resolve_exploration(st, task["task_id"], "unreachable", "disabled in complete scan",
                            evidence={"kind":"disabled_at_scan"})
        report = build_coverage(st)
        self.assertEqual(report["totals"]["uncovered_ref_count"], 0)
        self.assertEqual(report["totals"]["unreachable_ref_count"], 1)
        self.assertEqual(report["totals"]["unreachable_task_count"], 1)
        self.assertEqual(report["unreachable_tasks"][0]["reason"], "disabled in complete scan")

    def test_force_incomplete_reason_is_persisted_and_does_not_change_readiness(self):
        st = _new_pstate()
        st["pages"] = [{"name":"P", "url":"u", "canonical_url":"u", "scope_status":"included",
                         "scope_decision_evidence":{"kind":"explicit_scope_decision"}, "snapshot_file":__file__,
                         "state_ids":["s1"], "current_state_id":"s1"}]
        ensure_state(st,"s1","P","u",status="scanned",interactive_refs=["p1"],covered_refs=[],uncovered_refs=["p1"])
        ready_before = build_coverage(st)["ready_to_emit"]
        self.assertFalse(ready_before)
        args = SimpleNamespace(session="fixture", pages=None, force_incomplete=True,
                               incomplete_reason="接受一个未验证的原型提交分支", out="unused", project="fixture")
        captured = {}
        class PersistedAcceptance(Exception):
            pass
        def capture_acceptance(session, value):
            captured["state"] = value
            raise PersistedAcceptance()
        with mock.patch.object(emit_module, "load_pstate", return_value=st), \
             mock.patch("proto.state.save_pstate", side_effect=capture_acceptance):
            with self.assertRaises(PersistedAcceptance):
                emit_module.cmd_emit(args)
        acceptance = captured["state"]["incomplete_acceptances"][-1]
        self.assertFalse(acceptance["gate_ready_before_emit"])
        self.assertIn("提交分支", acceptance["reason"])
        self.assertFalse(build_coverage(captured["state"])["ready_to_emit"])
        source = inspect.getsource(emit_module.cmd_emit)
        self.assertIn("开发 LLM 阅读与实施步骤", source)
        self.assertIn("data/state-machine.json", source)
        self.assertIn("data/coverage.json", source)
        self.assertIn("本产物是页面结构、样式与可观察交互的参考", source)
        self.assertIn("Frontier 需要人工逐项复核", source)
        self.assertIn("强制不完整产物的接受原因与缺口必须保留", source)
        self.assertNotIn("七层快照结构（snapshot.json 各层对应内容）", source)
        self.assertNotIn("交互事件：产出页面关联事件", source)
        self.assertIn("不得视为全量覆盖", source)

    def test_readme_template_prioritizes_developer_handoff(self):
        import inspect
        source=inspect.getsource(emit_module.cmd_emit)
        self.assertIn("## 开发前提",source)
        self.assertIn("## 产物索引",source)
        self.assertIn("## 开发 LLM 阅读与实施步骤",source)
        self.assertIn("## 覆盖与限制",source)
        self.assertIn("当前有 {len(blocking_reasons)} 项未决或阻断事项",source)
        self.assertIn("逐项任务与证据见 `data/coverage.json`",source)
        self.assertIn("沿 `layout` 树从根到叶阅读实际节点",source)
        self.assertIn("状态圆点",source)
        self.assertIn("标为已观察、需求预期、mock 样例或未验证",source)
        self.assertIn("按需查阅用户提供的原型文件",source)
        self.assertIn("静态文件线索不等同运行时验证",source)
        self.assertIn("不据此扩大本轮需求范围",source)
        self.assertIn("形成实现映射后再编码",source)
        self.assertIn("按切片实现并验证",source)
        self.assertIn("不复制原型框架类名",source)
        self.assertIn("mock 值写成业务常量",source)

    def test_force_incomplete_requires_user_acceptance_reason(self):
        st = _new_pstate()
        out = os.path.join(os.path.expanduser("~"), "proto_force_gate_" + uuid.uuid4().hex)
        args = SimpleNamespace(session="fixture", pages=None, force_incomplete=True,
                               incomplete_reason="", out=out, project="fixture")
        with mock.patch.object(emit_module, "load_pstate", return_value=st):
            with contextlib.redirect_stdout(io.StringIO()) as stdout:
                emit_module.cmd_emit(args)
        self.assertIn("incomplete-reason", stdout.getvalue())
        self.assertFalse(os.path.exists(out))

    def test_emit_blocks_incomplete_session_before_creating_output(self):
        st = _new_pstate()
        fake_snapshot_path = os.path.abspath(__file__)
        st["pages"] = [{"name": "Demo", "url": "http://demo", "snapshot_file": fake_snapshot_path,
                         "state_ids": ["s1"], "current_state_id": "s1"}]
        ensure_state(st, "s1", "Demo", "http://demo", status="scanned",
                     interactive_refs=["p1"], covered_refs=[], uncovered_refs=["p1"])
        out = os.path.join(os.path.expanduser("~"), "proto_emit_gate_" + uuid.uuid4().hex)
        args = SimpleNamespace(session="fixture", pages=None, force_incomplete=False, out=out, project="fixture")
        with mock.patch.object(emit_module, "load_pstate", return_value=st):
            with contextlib.redirect_stdout(io.StringIO()) as stdout:
                emit_module.cmd_emit(args)
        self.assertIn("Coverage checks blocked emit", stdout.getvalue())
        self.assertFalse(os.path.exists(out))

    def test_action_classification_and_sensitive_snapshot_redaction(self):
        self.assertEqual(classify_action({"text": "Save settings", "tag": "button"}, "click"), "unknown-effect")
        self.assertEqual(classify_action({"text": "ordinary", "tag": "button"}, "click"), "unknown-effect")
        self.assertEqual(classify_action({"tag": "input", "type": "checkbox"}, "click"), "selection_candidate")
        self.assertEqual(classify_action({"text": "Select tab", "tag": "div", "role": "tab"}, "click"), "selection_candidate")
        self.assertEqual(classify_action({"text": "Organization name", "tag": "input"}, "fill"), "reversible_candidate")
        self.assertIn("<redacted>", STATE_SNAPSHOT_JS)
        self.assertIn("x.redacted", STATE_RESTORE_JS)
        self.assertIn("[role=tab]", STATE_SNAPSHOT_JS)
        self.assertIn("document.scrollingElement", STATE_SNAPSHOT_JS)
        self.assertNotIn(".el-pagination", STATE_SNAPSHOT_JS)

    def test_coverage_aggregates_states_and_observed_transitions(self):
        st = _new_pstate()
        st["pages"] = [{"name": "P", "url": "u", "snapshot_file": __file__,
                         "state_ids": ["s1", "s2"], "current_state_id": "s2"}]
        ensure_state(st, "s1", "P", "u", status="scanned", interactive_refs=["p1"], covered_refs=["p1"], uncovered_refs=[])
        ensure_state(st, "s2", "P", "u", status="scanned", interactive_refs=["p2"], covered_refs=[], uncovered_refs=["p2"])
        st["events"] = [{"page":"P","parent_state":"s1","state_id":"s2","ref":"p1","action":"click","outcome":"changed"}]
        report = build_coverage(st)
        self.assertEqual(report["totals"]["interactive_total"], 2)
        self.assertEqual(report["totals"]["interactive_covered"], 1)
        self.assertEqual(report["totals"]["state_count"], 2)
        self.assertEqual(report["totals"]["transition_count"], 1)
        self.assertEqual(report["totals"]["transition_changed_count"], 1)

    def test_overlay_structure_summary_does_not_reduce_pending_internal_refs(self):
        st = _new_pstate()
        st["pages"] = [{"name":"P", "url":"u", "canonical_url":"u", "scope_status":"included",
                         "scope_decision_evidence":{"kind":"explicit_scope_decision"},
                         "snapshot_file":__file__, "state_ids":["s1"], "current_state_id":"s1"}]
        ensure_state(st,"s1","P","u",status="scanned",interactive_refs=["p1","p2"],
                     covered_refs=["p1"],uncovered_refs=["p2"],
                     overlays=[{"ref":"ov1","kind":"dialog","title":"Edit","interactive_refs":["p1","p2"]}])
        report=build_coverage(st)
        self.assertFalse(report["ready_to_emit"])
        self.assertEqual(report["totals"]["uncovered_ref_count"],1)

    def test_overlay_internal_control_remains_an_individual_tap_task(self):
        st = _new_pstate()
        st["pages"] = [{"name":"P", "url":"u", "canonical_url":"u", "scope_status":"included",
                         "scope_decision_evidence":{"kind":"explicit_scope_decision"},
                         "snapshot_file":__file__, "state_ids":["s1"], "current_state_id":"s1"}]
        ensure_state(st, "s1", "P", "u", status="scanned", interactive_refs=["p1"],
                     interactive_items=[{"ref":"p1","text":"Dialog option","action_class":"selection_candidate"}],
                     covered_refs=[], uncovered_refs=["p1"],
                     overlays=[{"ref":"ov1","kind":"dialog","title":"Choice","interactive_refs":["p1"]}])
        enqueue_exploration(st, "tap", "P", "s1", {"ref":"p1","text":"Dialog option"}, "dialog inner control pending")
        report = build_coverage(st)
        self.assertFalse(report["ready_to_emit"])
        self.assertEqual(report["totals"]["uncovered_ref_count"], 1)
        task = st["exploration_queue"][0]
        with self.assertRaisesRegex(ValueError, "结构化 --proof"):
            resolve_exploration(st, task["task_id"], "unreachable", "dialog was scanned")
        self.assertEqual(task["status"], "pending")

    def test_coverage_blocks_discovery_truncation(self):
        st = _new_pstate()
        st["pages"] = [{"name":"P","url":"u","snapshot_file":__file__,"state_ids":["s1"],"current_state_id":"s1"}]
        ensure_state(st,"s1","P","u",status="scanned",interactive_refs=[],covered_refs=[],uncovered_refs=[],
                     scan_meta={"control_group_scan_truncated":True})
        report=build_coverage(st)
        self.assertFalse(report["ready_to_emit"])
        self.assertTrue(any("截断" in reason for reason in report["blocking_reasons"]))

    def test_event_dedup_preserves_distinct_outcomes(self):
        events = [
            {"ref": "p1", "action": "click", "ts": 1, "outcome": "no-change", "target": "el-id-12-3"},
            {"ref": "p1", "action": "click", "ts": 2, "outcome": "no-change", "target": "el-id-99-8"},
            {"ref": "p1", "action": "click", "ts": 3, "outcome": "changed", "target": "el-id-99-8"},
        ]
        compacted, folded = dedup_events(events)
        self.assertEqual(folded, 1)
        self.assertEqual(len(compacted), 2)
        self.assertEqual({e["outcome"] for e in compacted}, {"no-change", "changed"})


if __name__ == "__main__":
    unittest.main()
