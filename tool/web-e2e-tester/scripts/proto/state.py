# -*- coding: utf-8 -*-
"""原型模式会话状态（pages/excludes/events/notes）与浏览器连接辅助"""
import hashlib
import json, os, re, time
from dcore.consts import SESSION_BASE_DIR
from dcore.browser import resolve_target_page
from .scope import page_scope_status, normalize_route


def proto_state_file(sid):
    return os.path.join(SESSION_BASE_DIR, f"{sid}.proto.json")


def proto_workdir(sid):
    d = os.path.join(SESSION_BASE_DIR, f"proto_{sid}")
    os.makedirs(d, exist_ok=True)
    return d


def _new_pstate():
    return {
        "schema_version": "2.2",
        "proof_schema_version": 1,
        "ref_identity_version": 2,
        "pages": [], "excludes": [], "events": [], "notes": [],
        "states": {}, "exploration_queue": [], "critical_flows": [],
        "created_at": time.time(),
    }


def load_pstate(sid):
    f = proto_state_file(sid)
    st = None
    if os.path.exists(f):
        try:
            with open(f, "r", encoding="utf-8") as fp:
                st = json.load(fp)
        except Exception:
            st = None
    st = st if isinstance(st, dict) else _new_pstate()
    legacy_schema = int(str(st.get("schema_version", "2.0")).split(".")[0]) < 2 or not st.get("proof_schema_version")
    # 兼容旧 proto.json：旧字段保持不变，新字段惰性补齐。
    st.setdefault("schema_version", "2.2")
    st.setdefault("pages", [])
    st.setdefault("excludes", [])
    st.setdefault("events", [])
    st.setdefault("notes", [])
    st.setdefault("states", {})
    st.setdefault("exploration_queue", [])
    st.setdefault("critical_flows", [])
    st.setdefault("created_at", time.time())
    if st.get("proof_schema_version", 0) < 2:
        _migrate_legacy_proofs(st, legacy_schema=legacy_schema)
        st["proof_schema_version"] = 2
        st["schema_version"] = "2.2"
        save_pstate(sid, st)
    return st


def _migrate_legacy_proofs(st, legacy_schema=True):
    """Reopen legacy terminal marks unless a successful event/scan can back them."""
    states = st.get("states", {})
    events = st.get("events", [])
    for item in st.get("exploration_queue", []):
        if item.get("kind") in ("overlay", "overlay_review") and item.get("status") != "superseded":
            state = states.get(item.get("state_id")) or {}
            item["kind"] = "scan_state"
            item["target"] = {"url": state.get("url") or item.get("target", {}).get("url") or ""}
            item["status"] = "pending"
            item["reason"] = "legacy overlay summary lacked internal-ref coverage; a fresh scan is required"
            item.pop("resolution_evidence", None)
            item.pop("resolved_at", None)
            continue
        if item.get("status") not in ("completed", "unreachable") or item.get("resolution_evidence"):
            continue
        kind = item.get("kind")
        target = item.get("target") or {}
        ref = str(target.get("ref") or "")
        state = states.get(item.get("state_id")) or {}
        page = item.get("page") or ""
        valid_event = next((e for e in events if e.get("page") == page and e.get("ref") == ref
                            and e.get("parent_state") == item.get("state_id") and e.get("status") == "tapped"), None)
        if item.get("status") == "completed" and kind == "tap" and valid_event:
            item["resolution_evidence"] = {"kind": "tap_event", "event_id": valid_event.get("event_id")}
            continue
        if item.get("status") == "completed" and kind == "scan_state" and state.get("status") == "scanned":
            item["resolution_evidence"] = {"kind": "state_scan", "state_id": item.get("state_id")}
            continue
        item["status"] = "pending"
        item["resolution_reason"] = "legacy resolution had no verifiable proof; reopened"
        item.pop("resolved_at", None)
    if legacy_schema:
        for state in states.values():
            legacy = [x for x in state.get("unreachable_refs", []) if not isinstance(x, dict) or not x.get("evidence")]
            for entry in legacy:
                ref = entry.get("ref") if isinstance(entry, dict) else entry
                if ref and ref not in state.setdefault("uncovered_refs", []):
                    state["uncovered_refs"].append(ref)
            if legacy:
                state["unreachable_refs"] = [x for x in state.get("unreachable_refs", []) if x not in legacy]
    # Older schemas auto-promoted destinations. Reopen only legacy sessions for explicit scope review.
    if legacy_schema:
        for page in st.get("pages", []):
            if page.get("scope_status") == "jump_target" and not page.get("scope_decision_evidence"):
                page["scope_status"] = "pending"
                page["scope_reason"] = "legacy auto-promoted jump target; explicit scope decision required"


def _stable_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def make_state_id(page_name="", url="", snapshot=None, extra=None):
    """生成语义状态指纹；忽略视觉噪声与临时 DOM 形状，保留可观察业务状态。"""
    snap = snapshot or {}
    meta = snap.get("meta") or {}
    extra = extra or {}
    forms = snap.get("forms") or []
    paginations = snap.get("paginations") or []
    tables = snap.get("tables") or []
    overlays = snap.get("overlays") or []
    # tap 阶段没有完整快照，但 ZONE_SIG 仍可提供稳定的语义差分信号。
    if not forms and extra.get("formValues") is not None:
        forms = [{"signature": extra.get("formValues", "")}]
    if not paginations and extra.get("pagination"):
        paginations = [{"signature": extra.get("pagination")}]
    if not tables and extra.get("tableFirstRowDigest"):
        tables = [{"rowDigest": extra.get("tableFirstRowDigest")}]
    if not overlays and extra.get("overlays"):
        overlays = [{"signature": extra.get("overlays")}]
    compact = {
        "url": url or meta.get("url", ""),
        "breadcrumb": snap.get("breadcrumb", ""),
        "forms": forms,
        "paginations": paginations,
        "tables": [
            {k: t.get(k) for k in ("kind", "owner", "rowCount", "columns")}
            for t in tables
        ],
        "overlays": [
            {k: o.get(k) for k in ("kind", "title", "width")}
            for o in overlays
        ],
        "located_rows": extra.get("locatedRows", ""),
        "summary": extra.get("summary", ""),
    }
    return "st_" + hashlib.sha1(_stable_json(compact).encode("utf-8")).hexdigest()[:16]


def ensure_state(st, state_id, page="", url="", status="discovered", **fields):
    """登记状态，幂等；返回状态对象。"""
    states = st.setdefault("states", {})
    state = states.setdefault(state_id, {
        "state_id": state_id, "page": page, "url": url,
        "status": status, "created_at": time.time(),
        "scan_count": 0, "event_count": 0,
        "interactive_refs": [], "covered_refs": [],
        "uncovered_refs": [], "unreachable_refs": [], "children": [],
    })
    for key, value in fields.items():
        if value is not None:
            state[key] = value
    if page and not state.get("page"):
        state["page"] = page
    if url and not state.get("url"):
        state["url"] = url
    return state


def _task_identity_target(kind, target):
    """Exclude mutable labels/row values from task identity; retain them as display metadata."""
    target = target or {}
    if kind == "tap":
        return {"ref": target.get("ref")}
    if kind == "scroll":
        return {"ref": target.get("ref"), "index": target.get("index"), "axis": target.get("axis")}
    if kind == "control_group":
        return {"control_refs": sorted(target.get("control_refs", []))}
    if kind == "overlay":
        return {"kind": target.get("kind"), "title": target.get("title"), "trigger_ref": target.get("trigger_ref")}
    if kind == "frame":
        return {"src": target.get("src")}
    if kind == "shadow":
        return {"host": target.get("host")}
    return target


def enqueue_exploration(st, kind, page="", state_id="", target=None, reason="", priority=100):
    """登记任务；tap 保持状态级幂等，结构类任务按页面+目标收敛。"""
    queue = st.setdefault("exploration_queue", [])
    identity_target = _task_identity_target(kind, target)
    # tap 是行为分支，必须绑定到具体状态；scroll/control_group/overlay/frame/shadow 是结构边界，
    # 在同一页面内重复出现于多个状态时不应造成任务爆炸。
    identity = {"kind": kind, "page": page, "target": identity_target}
    if kind in ("tap", "scan_state"):
        identity["state_id"] = state_id
    key = _stable_json(identity)
    for item in queue:
        if item.get("key") == key:
            if target is not None:
                item["target"] = target  # 刷新显示元数据，但不创建重复任务
            if state_id:
                states = item.setdefault("state_ids", [])
                if item.get("state_id") and item["state_id"] not in states:
                    states.append(item["state_id"])
                item["state_id"] = item.get("state_id") or state_id
                if state_id not in states:
                    states.append(state_id)
            if item.get("status") == "superseded":
                item["status"] = "pending"
                item.pop("resolution_reason", None)
                item.pop("resolved_at", None)
                item["reactivated_at"] = time.time()
                return True
            return False
    task_id = "task_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]
    queue.append({"task_id": task_id, "key": key, "kind": kind, "page": page, "state_id": state_id,
                  "target": target, "reason": reason, "priority": priority,
                  "status": "pending", "created_at": time.time()})
    queue.sort(key=lambda x: (x.get("priority", 100), x.get("created_at", 0)))
    return True


def enqueue_state(st, state_id, reason="discovered", priority=100):
    queue = st.setdefault("exploration_queue", [])
    if any(x.get("state_id") == state_id and x.get("status") in ("pending", "running") for x in queue):
        return False
    queue.append({"state_id": state_id, "reason": reason, "priority": priority,
                  "status": "pending", "created_at": time.time()})
    queue.sort(key=lambda x: (x.get("priority", 100), x.get("created_at", 0)))
    return True


def reconcile_tap_tasks(st, page, state_id, live_refs, scan_generation=0, complete=True):
    """Reconcile one state; never supersede absent refs when candidate discovery was truncated."""
    if not complete:
        return 0
    live = set(str(x) for x in live_refs)
    changed = 0
    groups = {}
    queue = st.setdefault("exploration_queue", [])
    for item in queue:
        if item.get("kind") != "tap" or item.get("page") != page or item.get("state_id") != state_id:
            continue
        ref = str((item.get("target") or {}).get("ref", ""))
        if not ref:
            continue
        if ref not in live:
            if item.get("status") in ("pending", "running"):
                item["status"] = "superseded"
                item["resolution_reason"] = "该 ref 在同一状态的最新 scan 中已不存在；旧 ref 不再代表当前候选"
                item["superseded_at_scan_generation"] = scan_generation
                item["updated_at"] = time.time()
                changed += 1
            continue
        groups.setdefault(ref, []).append(item)
    for ref, items in groups.items():
        canonical_target = _task_identity_target("tap", {"ref": ref})
        canonical_key = _stable_json({"kind":"tap","page":page,"state_id":state_id,"target":canonical_target})
        # Prefer an already resolved task so a duplicate legacy pending task cannot reopen completed work.
        items.sort(key=lambda q: (q.get("status") not in ("completed", "unreachable"), q.get("created_at", 0)))
        keeper = items[0]
        keeper["key"] = canonical_key
        for duplicate in items[1:]:
            if duplicate.get("status") != "superseded":
                duplicate["status"] = "superseded"
                duplicate["resolution_reason"] = "同状态同 ref 的旧式重复任务已合并到稳定 ref 任务"
                duplicate["superseded_at_scan_generation"] = scan_generation
                duplicate["updated_at"] = time.time()
                changed += 1
    return changed


def mark_queue_state(st, state_id, status):
    """Internal scan-state transition; completion is backed by the scanned state itself."""
    for item in st.setdefault("exploration_queue", []):
        if (item.get("state_id") == state_id and item.get("kind") == "scan_state"
                and not (item.get("target") or {}).get("after_scroll")
                and item.get("status") in ("pending", "running")):
            state = (st.get("states") or {}).get(state_id) or {}
            if status == "completed" and state.get("status") != "scanned":
                continue
            item["status"] = status
            if status == "completed":
                item["resolution_evidence"] = {"kind": "state_scan", "state_id": state_id}
                item["resolution_reason"] = "该后继状态已完成全量扫描"
                item["resolved_at"] = time.time()
            item["updated_at"] = time.time()


RESOLUTION_EVIDENCE_KINDS = {
    "completed": {"tap_event", "state_scan", "scroll_scan", "branch_close"},
    "unreachable": {"disabled_at_scan", "attempt_failed", "scope_exclusion"},
}


class CoverageProofError(ValueError):
    """Keep the persisted validation message unchanged; expose English for CLI diagnostics."""

    def __init__(self, original, console_message):
        super().__init__(original)
        self.console_message = console_message


def validate_resolution_evidence(st, item, status, evidence):
    """Require typed proof tied to this exact task; prose reasons never resolve coverage."""
    if not isinstance(evidence, dict):
        raise CoverageProofError(f"{status} 需要结构化 --proof；--reason 仅作说明，不能单独解除待办", f"{status} requires structured --proof; --reason alone cannot resolve a task")
    kind = str(evidence.get("kind") or "")
    allowed = RESOLUTION_EVIDENCE_KINDS.get(status, set())
    if kind not in allowed:
        raise CoverageProofError(f"{status} 的 proof.kind 必须属于: {', '.join(sorted(allowed))}", f"Allowed proof.kind values for {status}: {', '.join(sorted(allowed))}")
    page = item.get("page") or ""
    task_state = item.get("state_id") or ""
    target = item.get("target") or {}
    ref = str(target.get("ref") or "")
    events = st.get("events", [])
    states = st.get("states", {})
    if kind in ("tap_event", "attempt_failed", "branch_close"):
        event_id_value = str(evidence.get("event_id") or "")
        ev = next((e for e in events if e.get("event_id") == event_id_value), None)
        if not ev or ev.get("page") != page or (ref and ev.get("ref") != ref):
            raise CoverageProofError("event proof 必须引用同页同 ref 的真实事件", "Event proof must reference an observed event on the same page and ref")
        if task_state and task_state not in (ev.get("parent_state"), ev.get("source_scan_state_id")):
            raise CoverageProofError("event proof 不属于该待办的源状态", "Event proof does not match the task's source state")
        if item.get("kind") == "tap" and ref:
            source = ev.get("source_scan_state_id") or ev.get("parent_state")
            source_state = states.get(source) or {}
            if (source_state.get("page") != page or source_state.get("status") != "scanned"
                    or ref not in set(source_state.get("interactive_refs") or [])):
                raise CoverageProofError("tap proof 源 scan state 未登记该 ref", "The tap proof ref is not registered in the source scan state")
        if kind == "tap_event" and (item.get("kind") != "tap" or not ref or ev.get("error") or ev.get("status") != "tapped"):
            raise CoverageProofError("tap_event proof 必须引用成功执行的同页同 ref tap", "tap_event proof must reference a successful tap on the same page and ref")
        if kind == "attempt_failed" and (item.get("kind") != "tap" or not ev.get("attempt_failed")):
            raise CoverageProofError("attempt_failed proof 只适用于有失败/禁用证据的 tap 任务", "attempt_failed proof requires a tap task with failure or disabled-state evidence")
        if kind == "branch_close":
            cleanup = ev.get("branch_cleanup") or {}
            scan_state_id = str(evidence.get("scan_state_id") or ev.get("state_id") or "")
            scanned_state = states.get(scan_state_id) or {}
            closed = any(cleanup.get(k) in ("cancelled", "x-closed", "closed-text", "closed-icon", "escaped", "toggled-closed")
                         for k in ("panel_closed", "overlay_closed"))
            if (item.get("kind") != "tap" or ev.get("status") != "tapped"
                    or not cleanup.get("scanned") or not closed
                    or scanned_state.get("page") != page or scanned_state.get("status") != "scanned"):
                raise CoverageProofError("branch_close proof 需要 tap 分支现场 scan 成功、实际关闭及同页扫描状态", "branch_close proof requires a successful branch scan, an actual close, and a scanned state on the same page")
    elif kind == "state_scan":
        state_id = str(evidence.get("state_id") or "")
        state = states.get(state_id) or {}
        scroll_followup = bool(target.get("after_scroll"))
        if (item.get("kind") != "scan_state" or (state_id != task_state and not scroll_followup)
                or state.get("page") != page or state.get("status") != "scanned"):
            raise CoverageProofError("state_scan proof 只能完成该任务绑定的同页已扫描状态", "state_scan proof only resolves a scanned state on the same page bound to this task")
        wanted_url = str(target.get("url") or "")
        if wanted_url and normalize_route(state.get("url")) != normalize_route(wanted_url):
            raise CoverageProofError("state_scan proof URL 与 scan task 目标不一致", "state_scan proof URL does not match the scan task target")
        if scroll_followup:
            scroll_task_id = str(target.get("scroll_task_id") or "")
            scroll_task = next((q for q in st.get("exploration_queue", [])
                                if q.get("task_id") == scroll_task_id and q.get("kind") == "scroll"), None)
            bound_scans = [q for q in st.get("exploration_queue", [])
                           if q.get("kind") == "scan_state" and q.get("page") == page
                           and (q.get("target") or {}).get("after_scroll")
                           and (q.get("target") or {}).get("scroll_task_id") == scroll_task_id]
            other_running = [q for q in st.get("exploration_queue", [])
                             if q.get("kind") == "scroll" and q.get("page") == page
                             and q.get("status") == "running" and q.get("task_id") != scroll_task_id]
            if (not scroll_task or scroll_task.get("page") != page
                    or scroll_task.get("status") not in ("running", "completed")
                    or not scroll_task.get("scroll_executed_at")
                    or state.get("scanned_at", 0) < scroll_task.get("scroll_executed_at", float("inf"))
                    or len(bound_scans) != 1 or bound_scans[0] is not item or other_running):
                raise CoverageProofError("after_scroll scan proof 必须唯一绑定该页指定滚动任务及其后续扫描", "after_scroll proof must uniquely reference the page's scroll task and its follow-up scan")
    elif kind == "scroll_scan":
        state_id = str(evidence.get("state_id") or "")
        state = states.get(state_id) or {}
        executed = float(item.get("scroll_executed_at") or 0)
        before, after = item.get("scroll_before"), item.get("scroll_after")
        scan_task = next((q for q in st.get("exploration_queue", [])
                          if q.get("task_id") == item.get("followup_scan_task_id") and q.get("kind") == "scan_state"), None)
        scan_target = (scan_task or {}).get("target") or {}
        scan_resolution = (scan_task or {}).get("resolution_evidence") or {}
        if (item.get("kind") != "scroll" or state.get("page") != page or state.get("status") != "scanned"
                or not state.get("scanned_at") or state.get("scanned_at") < executed
                or not executed or not before or not after or before == after
                or not scan_task or scan_task.get("status") != "completed"
                or scan_target.get("scroll_task_id") != item.get("task_id")
                or scan_resolution.get("state_id") != state_id):
            raise CoverageProofError("scroll_scan proof 需要同页差分、指定后继 scan 及其有效记录", "scroll_scan proof requires a same-page diff and a valid record of the specified follow-up scan")
    elif kind == "scope_exclusion":
        target_page_name = str(evidence.get("target_page") or "")
        target_page = next((p for p in st.get("pages", []) if p.get("name") == target_page_name), None)
        decision = (target_page or {}).get("scope_decision_evidence") or {}
        if not target_page or target_page.get("scope_status") != "excluded" or decision.get("kind") != "explicit_scope_decision":
            raise CoverageProofError("scope_exclusion proof 必须引用用户显式排除的目标页", "scope_exclusion proof must reference a page explicitly excluded by the user")
        href = str(evidence.get("href") or target.get("href") or "")
        if not href or normalize_route(href) != normalize_route(target_page.get("canonical_url") or target_page.get("url")):
            raise CoverageProofError("scope_exclusion proof href 必须精确匹配被排除页 canonical route", "scope_exclusion proof href must match the excluded page's canonical route exactly")
        source_state = states.get(task_state) or {}
        scanned_link = next((x for x in source_state.get("interactive_items", []) if x.get("ref") == ref), None)
        if (not target.get("href") or normalize_route(target.get("href")) != normalize_route(href)
                or not scanned_link or normalize_route(scanned_link.get("href")) != normalize_route(href)):
            raise CoverageProofError("scope_exclusion proof 必须匹配该 ref 在同状态 scan 快照记录的 href", "scope_exclusion proof must match the href recorded for this ref in the same scan state")
        if (item.get("kind") != "tap" or not ref or source_state.get("page") != page
                or source_state.get("status") != "scanned"):
            raise CoverageProofError("scope_exclusion 仅可裁决同页同状态扫描记录的 tap href", "scope_exclusion applies only to a tap href recorded on the same page and scan state")
    elif kind == "disabled_at_scan":
        state = states.get(task_state) or {}
        target_item = next((x for x in state.get("interactive_items", []) if x.get("ref") == ref), None)
        if (item.get("kind") != "tap" or not target_item or not target_item.get("disabled")
                or state.get("page") != page or state.get("status") != "scanned"): 
            raise CoverageProofError("disabled_at_scan proof 要求同页同状态快照明确记录 disabled=true", "disabled_at_scan proof requires disabled=true in the same page and state snapshot")
    return {"kind": kind, **{k: v for k, v in evidence.items() if k != "kind"}}


def resolve_exploration(st, task_id, status, reason="", evidence=None):
    """显式裁决待办；completed/unreachable 都必须有结构化、账本可核验证据。"""
    if status not in ("completed", "unreachable"):
        raise ValueError("Exploration task status must be completed or unreachable")
    for item in st.setdefault("exploration_queue", []):
        if item.get("task_id") != task_id:
            continue
        if item.get("status") == "superseded":
            raise ValueError("A complete rescan of the same state superseded this ref; it cannot be resolved")
        proof = validate_resolution_evidence(st, item, status, evidence)
        item["status"] = status
        item["resolution_reason"] = str(reason or "").strip()
        item["resolution_evidence"] = proof
        item["resolved_at"] = time.time()
        item["updated_at"] = time.time()
        if item.get("kind") == "tap":
            state = st.setdefault("states", {}).get(item.get("state_id"), {})
            ref = (item.get("target") or {}).get("ref")
            if ref:
                if status == "completed":
                    state["covered_refs"] = list(dict.fromkeys(state.get("covered_refs", []) + [ref]))
                state["uncovered_refs"] = [x for x in state.get("uncovered_refs", []) if x != ref]
                if status == "unreachable":
                    state.setdefault("unreachable_refs", []).append({"ref": ref, "reason": str(reason or "").strip(), "evidence": proof})
        return item
    return None


def record_tap_task_completion(st, event):
    """Complete only the exact pending tap task backed by a persisted successful event."""
    event_id_value = str(event.get("event_id") or "")
    if not event_id_value or event.get("status") != "tapped":
        return 0
    changed = 0
    source_state_id = event.get("source_scan_state_id") or event.get("parent_state")
    source_state = (st.get("states") or {}).get(source_state_id) or {}
    event_ref = str(event.get("ref") or "")
    if (source_state.get("page") != event.get("page") or source_state.get("status") != "scanned"
            or event_ref not in set(source_state.get("interactive_refs") or [])):
        return 0
    for item in st.setdefault("exploration_queue", []):
        target = item.get("target") or {}
        if (item.get("kind") == "tap" and item.get("page") == event.get("page")
                and item.get("state_id") == source_state_id
                and str(target.get("ref") or "") == event_ref
                and item.get("status") in ("pending", "running")):
            item["status"] = "completed"
            item["resolution_reason"] = "成功 tap 事件已记录"
            item["resolution_evidence"] = {"kind": "tap_event", "event_id": event_id_value}
            item["resolved_at"] = time.time()
            item["updated_at"] = time.time()
            changed += 1
    source_state["covered_refs"] = list(dict.fromkeys((source_state.get("covered_refs") or []) + [event_ref]))
    source_state["uncovered_refs"] = [x for x in source_state.get("uncovered_refs", []) if x != event_ref]
    return changed


def complete_scroll_tasks(st, page, state_id):
    """Complete scroll tasks only after a fresh same-page scan follows an observed scroll difference."""
    state = (st.get("states") or {}).get(state_id) or {}
    if state.get("page") != page or state.get("status") != "scanned" or not state.get("scanned_at"):
        return 0
    changed = 0
    for item in st.setdefault("exploration_queue", []):
        scan_task = next((q for q in st.get("exploration_queue", [])
                          if q.get("task_id") == item.get("followup_scan_task_id") and q.get("kind") == "scan_state"), None)
        if (item.get("kind") != "scroll" or item.get("page") != page or item.get("status") != "running"
                or not item.get("scroll_executed_at") or state["scanned_at"] < item["scroll_executed_at"]
                or not scan_task or scan_task.get("status") != "completed"
                or (scan_task.get("resolution_evidence") or {}).get("state_id") != state_id):
            continue
        before, after = item.get("scroll_before"), item.get("scroll_after")
        if not before or not after or before == after:
            continue
        item["status"] = "completed"
        item["resolution_evidence"] = {"kind": "scroll_scan", "state_id": state_id}
        item["resolution_reason"] = "滚动差分后同页已重新 scan"
        item["resolved_at"] = time.time()
        item["updated_at"] = time.time()
        changed += 1
    return changed


def complete_scan_task(st, page, url, state_id):
    """新 scan 后完成同页面/目标 URL 的待 scan_state 任务。"""
    changed = 0
    for item in st.setdefault("exploration_queue", []):
        target = item.get("target") or {}
        scroll_followup = bool(target.get("after_scroll"))
        scroll_task = None
        if scroll_followup:
            scroll_task = next((q for q in st.get("exploration_queue", [])
                                if q.get("task_id") == target.get("scroll_task_id") and q.get("kind") == "scroll"), None)
        if item.get("kind") == "scan_state" and item.get("page") == page \
                and (item.get("state_id") == state_id or scroll_followup) \
                and (not target.get("url") or normalize_route(target.get("url")) == normalize_route(url)) \
                and (not scroll_followup or (scroll_task and scroll_task.get("page") == page
                     and scroll_task.get("status") == "running" and scroll_task.get("scroll_executed_at"))) \
                and item.get("status") in ("pending", "running"): 
            state = (st.get("states") or {}).get(state_id) or {}
            if state.get("status") != "scanned":
                continue
            if scroll_followup:
                if not target.get("scroll_task_id") or not scroll_task:
                    continue
                competing = [q for q in st.get("exploration_queue", [])
                             if q.get("kind") == "scan_state" and q.get("page") == page
                             and (q.get("target") or {}).get("after_scroll")
                             and (q.get("target") or {}).get("scroll_task_id") == target.get("scroll_task_id")
                             and q.get("status") in ("pending", "running")]
                running_scrolls = [q for q in st.get("exploration_queue", [])
                                   if q.get("kind") == "scroll" and q.get("page") == page
                                   and q.get("status") == "running"]
                if (len(competing) != 1 or competing[0] is not item or len(running_scrolls) != 1
                        or running_scrolls[0] is not scroll_task):
                    continue
            evidence = {"kind": "state_scan", "state_id": state_id}
            item["status"] = "completed"
            item["resolved_state_id"] = state_id
            item["resolution_evidence"] = evidence
            item["resolution_reason"] = "目标页面/状态已完成全量 scan"
            if scroll_followup:
                scroll_task["followup_scan_task_id"] = item.get("task_id")
            item["resolved_at"] = time.time()
            item["updated_at"] = time.time()
            changed += 1
    return changed


def _flow_step_unverified(st, step):
    if step.get("status") not in ("verified", "not_applicable"):
        return True
    if step.get("status") == "verified":
        if not str(step.get("observed") or "").strip():
            return True
        from .workflow import evidence_ref_errors
        return not step.get("evidence") or bool(evidence_ref_errors(st, step.get("evidence", [])))
    return False


def build_coverage(st, page_filter=None, *, console=False):
    """构造可审计覆盖度报告；将未知和未完成显式列出，不把发现等同于覆盖。"""
    states = st.get("states", {})
    all_pages = st.get("pages", [])
    requested_names = set(page_filter or [p.get("name", "") for p in all_pages if page_scope_status(p) != "excluded"])
    selected_pages = [p for p in all_pages if p.get("name", "") in requested_names and page_scope_status(p) != "excluded"]
    pending_scope_pages = [p for p in selected_pages if page_scope_status(p) == "pending"]
    jump_target_pages = [p for p in selected_pages if page_scope_status(p) == "jump_target"]
    selected_names = {p.get("name", "") for p in selected_pages}
    page_state_ids = {sid for p in selected_pages for sid in p.get("state_ids", [])}
    queue = [q for q in st.get("exploration_queue", [])
             if q.get("page") in selected_names or q.get("state_id") in page_state_ids]
    pages = []
    reasons = []

    def add_reason(original, english):
        reasons.append(english if console else original)

    transitions = []
    transition_keys = set()
    for page in selected_pages:
        page_name = page.get("name", "")
        state_ids = page.get("state_ids", [])
        page_states = [states[sid] for sid in state_ids if sid in states]
        for ev in st.get("events", []):
            if ev.get("page") != page_name:
                continue
            parent, child = ev.get("parent_state"), ev.get("state_id")
            key = _stable_json({"parent": parent, "child": child, "ref": ev.get("ref"), "action": ev.get("action"), "outcome": ev.get("outcome")})
            if key in transition_keys:
                continue
            transition_keys.add(key)
            transitions.append({"page": page_name, "from_state": parent, "to_state": child,
                                "ref": ev.get("ref"), "action": ev.get("action"), "outcome": ev.get("outcome"),
                                "changed": parent != child})
        latest_id = page.get("current_state_id")
        latest = states.get(latest_id, {})
        uncovered = [{"state_id": x.get("state_id"), "refs": x.get("uncovered_refs", [])}
                     for x in page_states if x.get("uncovered_refs")]
        unscanned_discovered = [{"state_id": x.get("state_id"), "refs": x.get("discovered_refs", [])}
                                for x in page_states if x.get("status") != "scanned" and x.get("discovered_refs")]
        unreachable = [{"state_id": x.get("state_id"), "refs": x.get("unreachable_refs", [])}
                       for x in page_states if x.get("unreachable_refs")]
        page_tasks = [q for q in queue if q.get("page") == page_name and q.get("status") in ("pending", "running")]
        scanned = bool(page.get("snapshot_file") and os.path.exists(page.get("snapshot_file", "")))
        discovery_limits = []
        for x in page_states:
            scan_meta = x.get("scan_meta") or {}
            discovery = x.get("interactive_discovery") or {}
            if discovery.get("candidate_truncated") or discovery.get("dom_scan_truncated"):
                discovery_limits.append({"state_id": x.get("state_id"), "kind": "interactive-discovery-truncated", "details": discovery})
            for k in ("scroll_scan_truncated", "control_group_scan_truncated", "pagination_scan_truncated"):
                if scan_meta.get(k):
                    discovery_limits.append({"state_id": x.get("state_id"), "kind": k})
        page_item = {
            "page": page_name,
            "scope_status": page_scope_status(page),
            "scope_reason": page.get("scope_reason", ""),
            "canonical_url": page.get("canonical_url", ""),
            "url": page.get("url", ""),
            "scanned": scanned,
            "state_count": len(page_states),
            "current_state_id": latest_id,
            "interactive_total": sum(len(x.get("interactive_refs", [])) for x in page_states),
            "interactive_covered": sum(len(x.get("covered_refs", [])) for x in page_states),
            "uncovered_refs": uncovered,
            "unscanned_discovered_refs": unscanned_discovered,
            "unreachable_refs": unreachable,
            "transitions_observed": sum(1 for t in transitions if t["page"] == page_name),
            "discovery_limits": discovery_limits,
            "unknown_boundaries": [{"state_id": x.get("state_id"), "frames": x.get("discovered_frames", []), "shadow_roots": x.get("discovered_shadow_roots", [])}
                                   for x in page_states if x.get("discovered_frames") or x.get("discovered_shadow_roots")],
            "pending_tasks": [{"task_id": q.get("task_id"), "kind": q.get("kind"), "target": q.get("target"), "reason": q.get("reason")} for q in page_tasks],
            "needs_scan": bool(page.get("needs_scan")),
        }
        pages.append(page_item)
        if page_scope_status(page) == "pending":
            add_reason(f"页面 {page_name} 的语义范围尚待 LLM 判定", f"Page {page_name} is awaiting a scope decision.")
        if page_scope_status(page) in ("included", "jump_target") and (page.get("scope_decision_evidence") or {}).get("kind") != "explicit_scope_decision":
            add_reason(f"页面 {page_name} 缺少显式 scope 决策证据", f"Page {page_name} lacks explicit scope-decision evidence.")
        if not scanned or page_item["needs_scan"]:
            add_reason(f"页面 {page_name} 尚未完成 scan", f"Page {page_name} still needs a scan.")
        if scanned and not state_ids:
            add_reason(f"页面 {page_name} 是旧版快照，无状态覆盖账本；请重新 scan 或 force-incomplete",
                       f"Page {page_name} has a legacy snapshot without a state ledger. Rescan or use --force-incomplete.")
        uncovered_count = sum(len(x.get("refs", [])) for x in uncovered)
        if uncovered_count:
            add_reason(f"页面 {page_name} 有 {uncovered_count} 个未触达 ref", f"Page {page_name} has {uncovered_count} uncovered refs.")
        if unscanned_discovered:
            count = sum(len(x.get("refs", [])) for x in unscanned_discovered)
            add_reason(f"页面 {page_name} 有 {count} 个动作后新发现 ref 尚未 scan 并归属覆盖",
                       f"Page {page_name} has {count} newly discovered refs without a follow-up scan.")
        if discovery_limits:
            add_reason(f"页面 {page_name} 存在候选发现截断，不能证明交互穷尽；需扩充扫描或显式记录剩余不可观察范围",
                       f"Candidate discovery on page {page_name} was truncated. Expand the scan or document the remaining gap.")

    critical_flows = []
    for flow in st.get("critical_flows", []):
        flow_steps = flow.get("steps", [])
        included_steps = [step for step in flow_steps
                          if not step.get("page") or step.get("page") in selected_names]
        if not included_steps:
            continue
        flow_view = {"flow_id": flow.get("flow_id"), "title": flow.get("title"),
                     "source": flow.get("source"), "status": flow.get("status"),
                     "steps": [{k: step.get(k) for k in ("step_id", "description", "page", "trigger_ref",
                                                             "expected", "observed", "branch_key", "source",
                                                             "status", "evidence", "reason")}
                               for step in included_steps]}
        critical_flows.append(flow_view)
        from .workflow import evidence_ref_errors
        for step in included_steps:
            flow_label = flow.get("title") or flow.get("flow_id")
            step_label = step.get("description") or step.get("step_id")
            if step.get("status") not in ("verified", "not_applicable"):
                step_status = step.get('status') or 'planned'
                add_reason(f"关键流程 {flow_label} / {step_label} 尚未验证（{step_status}）",
                           f"Critical flow {flow_label} / {step_label} is unverified ({step_status}).")
            if step.get("status") == "verified":
                if not str(step.get("observed") or "").strip():
                    add_reason(f"关键流程 {flow_label} / {step_label} 缺少实际观察结果",
                               f"Critical flow {flow_label} / {step_label} has no actual observation.")
                invalid_refs = evidence_ref_errors(st, step.get("evidence", []))
                if not step.get("evidence") or invalid_refs:
                    detail = "无证据引用" if not step.get("evidence") else "无效引用 " + ", ".join(invalid_refs)
                    detail_en = "No evidence references" if not step.get("evidence") else "Invalid references: " + ", ".join(invalid_refs)
                    add_reason(f"关键流程 {flow_label} / {step_label} 验证证据无效：{detail}",
                               f"Critical flow {flow_label} / {step_label} has invalid verification evidence: {detail_en}.")
    if not st.get("pages"):
        add_reason("没有登记页面", "No pages registered.")
    if st.get("pages") and not any(p.get("snapshot_file") and os.path.exists(p.get("snapshot_file", "")) for p in st.get("pages", [])):
        add_reason("没有任何已完成快照的页面", "No page has a completed snapshot.")
    pending = [q for q in queue if q.get("status") in ("pending", "running")]
    terminal_tasks = [q for q in queue if q.get("status") in ("completed", "unreachable")]
    unreachable_tasks = [q for q in queue if q.get("status") == "unreachable"]
    invalid_terminal_tasks = []
    for task in terminal_tasks:
        try:
            validate_resolution_evidence(st, task, task.get("status"), task.get("resolution_evidence"))
        except (ValueError, TypeError) as exc:
            error = getattr(exc, "console_message", str(exc)) if console else str(exc)
            invalid_terminal_tasks.append({"task_id": task.get("task_id"), "error": error})
    if invalid_terminal_tasks:
        count = len(invalid_terminal_tasks)
        add_reason(f"有 {count} 个终态任务的结构化证据无效，不能通过门禁",
                   f"{count} resolved tasks have invalid structured evidence.")
    for task in pending:
        reason = task.get("reason") or "待探索"
        target = task.get('target') or task.get('page') or task.get('state_id')
        kind = task.get('kind')
        reason_en = task.get('reason') or 'awaiting exploration'
        add_reason(f"{kind} 任务待完成：{target}（{reason}）",
                   f"Pending {kind} task: {target} ({reason_en}).")

    counts = {kind: sum(1 for q in queue if q.get("kind") == kind and q.get("status") in ("pending", "running"))
              for kind in ("tap", "control_group", "scroll", "overlay", "frame", "shadow", "scan_state")}
    return {
        "schema_version": "1.1",
        "pages": pages,
        "scope_pending_pages": [{"page": p.get("name"), "url": p.get("canonical_url") or p.get("url"), "reason": p.get("scope_reason", "")}
                                for p in pending_scope_pages],
        "scope_excluded_pages": [{"page": p.get("name"), "url": p.get("canonical_url") or p.get("url"), "reason": p.get("scope_reason", "")}
                                  for p in all_pages if page_scope_status(p) == "excluded"],
        "scope_jump_pages": [{"page": p.get("name"), "url": p.get("canonical_url") or p.get("url"), "reason": p.get("scope_reason", ""),
                              "source": p.get("scope_source", {})}
                             for p in jump_target_pages],
        "transitions": transitions,
        "critical_flows": critical_flows,
        "critical_flow_step_count": sum(len(x.get("steps", [])) for x in critical_flows),
        "critical_flow_unverified_count": sum(1 for flow in st.get("critical_flows", []) for step in flow.get("steps", [])
                                               if (not step.get("page") or step.get("page") in selected_names)
                                               and _flow_step_unverified(st, step)),
        "unreachable_tasks": [{"task_id": q.get("task_id"), "kind": q.get("kind"), "page": q.get("page"),
                               "target": q.get("target"), "reason": q.get("resolution_reason", ""),
                               "resolution_evidence": q.get("resolution_evidence")}
                              for q in unreachable_tasks],
        "invalid_terminal_tasks": invalid_terminal_tasks,
        "superseded_tasks": [{"task_id": q.get("task_id"), "kind": q.get("kind"), "page": q.get("page"),
                              "state_id": q.get("state_id"), "target": q.get("target"), "reason": q.get("resolution_reason", "")}
                             for q in queue if q.get("status") == "superseded"],
        "totals": {
            "page_count": len(selected_pages),
            "included_page_count": sum(1 for p in selected_pages if page_scope_status(p) == "included"),
            "jump_target_page_count": len(jump_target_pages),
            "pending_scope_page_count": len(pending_scope_pages),
            "excluded_page_count": sum(1 for p in all_pages if page_scope_status(p) == "excluded"),
            "state_count": sum(p["state_count"] for p in pages),
            "transition_count": len(transitions),
            "transition_changed_count": sum(1 for t in transitions if t["changed"]),
            "interactive_total": sum(p["interactive_total"] for p in pages),
            "interactive_covered": sum(p["interactive_covered"] for p in pages),
            "uncovered_ref_count": sum(sum(len(x.get("refs", [])) for x in p["uncovered_refs"]) for p in pages),
            "unreachable_ref_count": sum(sum(len(x.get("refs", [])) for x in p["unreachable_refs"]) for p in pages),
            "unreachable_task_count": len(unreachable_tasks),
            "superseded_task_count": sum(1 for q in queue if q.get("status") == "superseded"),
            "pending_tasks": len(pending),
            "critical_flow_count": len(critical_flows),
            "critical_flow_step_count": sum(len(x.get("steps", [])) for x in critical_flows),
            "critical_flow_unverified_count": sum(1 for flow in st.get("critical_flows", []) for step in flow.get("steps", [])
                                                   if (not step.get("page") or step.get("page") in selected_names)
                                                   and _flow_step_unverified(st, step)),
            "pending_by_kind": counts,
        },
        "ready_to_emit": len(reasons) == 0,
        "blocking_reasons": reasons,
    }


def write_coverage(sid, st, page_filter=None):
    path = os.path.join(proto_workdir(sid), "coverage.json")
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(build_coverage(st, page_filter), fp, ensure_ascii=False, indent=2)
    return path


def state_coverage(st):
    states = list(st.get("states", {}).values())
    return {
        "states": len(states),
        "scanned": sum(1 for x in states if x.get("status") in ("scanned", "covered")),
        "pending": sum(1 for x in st.get("exploration_queue", []) if x.get("status") == "pending"),
        "running": sum(1 for x in st.get("exploration_queue", []) if x.get("status") == "running"),
        "completed": sum(1 for x in st.get("exploration_queue", []) if x.get("status") == "completed"),
        "superseded": sum(1 for x in st.get("exploration_queue", []) if x.get("status") == "superseded"),
    }


def save_pstate(sid, st):
    with open(proto_state_file(sid), "w", encoding="utf-8") as fp:
        json.dump(st, fp, ensure_ascii=False, indent=2)


def slug(name):
    s = re.sub(r'[\\/:*?"<>|\s]+', "_", str(name or "page")).strip("_")
    return s[:60] or "page"


def find_page(st, name):
    for p in st["pages"]:
        if p["name"] == name:
            return p
    return None


# ============================ 事件去重（重复 tap 折叠） ============================

# 自动生成的 DOM id（如 el-id-7549-153）每次渲染都会变，属噪声，不参与去重比较
_VOLATILE_ID_RE = re.compile(r"el-id-\d+-\d+")


def event_id(ev):
    """Stable event identifier derived from semantic observation, excluding time, volatile IDs, and geometry diagnostics."""
    payload = {k: v for k, v in ev.items() if k not in ("ts", "event_id", "ok", "status", "geometry_evidence")}
    normalized = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return "ev_" + hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:16]


def event_sig(ev):
    """事件去重签名：忽略 ts/event_id 与自动生成的 DOM id，其余字段全部参与比较。
    同一 ref 被重复 tap 时，若观测结果一致（仅 ts / el-id 不同），签名相同。"""
    def norm(v):
        if isinstance(v, str):
            return _VOLATILE_ID_RE.sub("el-id-*", v)
        if isinstance(v, dict):
            return {k: norm(x) for k, x in v.items()}
        if isinstance(v, list):
            return [norm(x) for x in v]
        return v

    payload = {k: norm(v) for k, v in ev.items() if k not in ("ts", "event_id", "ok", "status", "geometry_evidence")}
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def dedup_events(events):
    """折叠同一 ref 的重复 tap：签名相同者只保留最后一次观测（最新状态），
    并保持首次出现的位置顺序。返回 (去重后列表, 被折叠条数)。

    背景：重扫后重新 tap 同一元素会产生内容完全一致的事件（仅 ts 与 el-id 不同），
    导致结构册第 3 节行数 > 覆盖度分母、pages/*.html 出现重复 data-branch 块。"""
    seen = {}
    order = []
    for e in events:
        e.setdefault("event_id", event_id(e))
        sig = event_sig(e)
        if sig not in seen:
            order.append(sig)
        seen[sig] = e  # 后到者覆盖，保留最新观测
    out = [seen[s] for s in order]
    return out, len(events) - len(out)


# ============================ 浏览器连接辅助 ============================

def connect(session_id, tab=None):
    return resolve_target_page(session_id, tab)


def disconnect(p, browser, cdp_stop=None):
    try:
        browser.close()
    except Exception:
        pass
    try:
        p.stop()
    except Exception:
        pass
    if cdp_stop:
        try:
            cdp_stop()
        except Exception:
            pass


def wait_settled(page, rounds=3, per_ms=250, check=None):
    """轻量稳定等待：readyState + 有界微等待（原型模式不做资源轮询截图）"""
    for _ in range(rounds):
        if check:
            check()
        try:
            ready = page.evaluate("() => document.readyState") == "complete"
        except Exception:
            ready = False
        page.wait_for_timeout(per_ms)
        if check:
            check()
        if ready:
            return
