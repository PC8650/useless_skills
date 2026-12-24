# -*- coding: utf-8 -*-
"""LLM 探索前沿（frontier）：只读候选账本，不执行动作、不推断业务语义。"""
import json

from .state import page_scope_status
from .traverse import is_branch_state, plan_branch_refs


def _page_by_name(st, name):
    return next((p for p in st.get("pages", []) if p.get("name") == name), None)


def _ref_item(item, attempted=False):
    item = item or {}
    return {
        "ref": item.get("ref"),
        "text": item.get("text", ""),
        "tag": item.get("tag", ""),
        "role": item.get("role", ""),
        "kind": item.get("kind", "click"),
        "href": item.get("href", ""),
        "path": item.get("path", ""),
        "semantic_owner": item.get("semantic_owner", ""),
        "discovery_evidence": item.get("discovery_evidence", ""),
        "disabled": bool(item.get("disabled")),
        "action_class": item.get("action_class", "unknown-effect"),
        "attempted": bool(attempted),
    }


def _state_ref_candidates(st, page_name, state, state_id, branch=False, trigger_ref=""):
    items = {x.get("ref"): x for x in state.get("interactive_items", []) if x.get("ref")}
    if branch:
        refs = plan_branch_refs(state, trigger_ref)
    else:
        covered = set(state.get("covered_refs", []))
        refs = [str(x) for x in state.get("uncovered_refs", []) if str(x) not in covered]
    attempted = set((state.get("branch_revisit") or {}).get("processed_refs", []))
    out = []
    for ref in refs:
        ref = str(ref)
        item = items.get(ref) or {"ref": ref}
        out.append(_ref_item(item, attempted=ref in attempted))
    return out


def _surface_summary(state):
    state = state or {}
    overlay = state.get("overlay") or {}
    panel = state.get("panel") or {}
    return {
        "overlay": ({"kind": overlay.get("kind"), "title": overlay.get("title"),
                     "text": (overlay.get("text") or "")[:300],
                     "buttons": [b.get("text", "") for b in (overlay.get("buttons") or [])[:12]]}
                    if overlay else None),
        "panel": ({"kind": panel.get("kind"), "lib_hint": panel.get("lib"),
                   "option_count": panel.get("optionCount", 0),
                   "options": [x.get("text", "") for x in (panel.get("options") or [])[:20]]}
                  if panel else None),
    }


def _pending_tasks(st, page_name, state_id=None):
    tasks = []
    for q in st.get("exploration_queue", []):
        if q.get("status") not in ("pending", "running"):
            continue
        if q.get("page") != page_name:
            continue
        if state_id is None:
            if q.get("state_id") not in (None, ""):
                continue
        elif q.get("state_id") != state_id:
            continue
        if q.get("kind") == "tap":
            # tap refs 已由 state frontier 显式列出，避免同一候选重复出现。
            continue
        tasks.append({
            "task_id": q.get("task_id"),
            "kind": q.get("kind"),
            "state_id": q.get("state_id"),
            "target": q.get("target") or {},
            "reason": q.get("reason") or "",
            "priority": q.get("priority", 100),
        })
    return tasks


def build_frontier(st, page_filter=None, *, console=False):
    """构造 LLM 主动探索候选；只读，不改变 session 状态。"""
    selected = []
    for p in st.get("pages", []):
        status = page_scope_status(p)
        if status not in ("included", "jump_target"):
            continue
        if page_filter and p.get("name") not in page_filter:
            continue
        selected.append(p)

    pages = []
    scope_candidates = []
    post_action_scans = []
    critical_flows = []
    totals = {
        "page_count": len(selected),
        "branch_state_count": 0,
        "state_count": 0,
        "pending_ref_count": 0,
        "pending_task_count": 0,
    }

    for pg in selected:
        page_name = pg.get("name", "")
        states = []
        state_ids = pg.get("state_ids", [])
        current_state_id = pg.get("current_state_id")
        for sid in state_ids:
            state = st.get("states", {}).get(sid) or {}
            if state.get("status") != "scanned":
                if state.get("discovery_source"):
                    post_action_scans.append({"page": page_name, "state_id": sid,
                                              "url": state.get("url") or "",
                                              "trigger_ref": (state.get("discovery_source") or {}).get("trigger_ref"),
                                              "reason": ("The post-tap state has not been scanned. A zone summary alone does not establish coverage."
                                                          if console else "tap 后状态尚未 scan；不能据当前 zone summary 当作后继逻辑已覆盖")})
                continue
            trigger_ref = (state.get("discovery_source") or {}).get("trigger_ref") or ""
            branch = is_branch_state(state)
            refs = _state_ref_candidates(
                st, page_name, state, sid,
                branch=branch,
                trigger_ref=trigger_ref,
            )
            tasks = _pending_tasks(st, page_name, sid)
            if not refs and not tasks:
                continue
            trigger_item = next((x for x in state.get("interactive_items", []) if x.get("ref") == trigger_ref), None)
            surface = _surface_summary(state)
            entry = {
                "kind": "branch_state" if branch else "page_state",
                "page": page_name,
                "scope_status": page_scope_status(pg),
                "state_id": sid,
                "is_current": sid == current_state_id,
                "url": state.get("url") or pg.get("canonical_url") or pg.get("url") or "",
                "trigger_ref": trigger_ref if branch else None,
                "trigger_item": _ref_item(trigger_item) if trigger_item else None,
                "surfaces": surface,
                "overlay_count": state.get("overlay_count", 0),
                "table_count": state.get("table_count", 0),
                "unknown_control_group_count": state.get("unknown_control_group_count", 0),
                "discovery_source": state.get("discovery_source") or {},
                "branch_revisit": state.get("branch_revisit") or {},
                "pending_refs": refs,
                "pending_ref_count": len(refs),
                "pending_tasks": tasks,
                "pending_task_count": len(tasks),
            }
            states.append(entry)
            totals["pending_ref_count"] += len(refs)
            totals["pending_task_count"] += len(tasks)
            if branch:
                totals["branch_state_count"] += 1

        # 结构任务可能挂页而不挂具体 state；单独列出，避免漏掉滚动/frame/shadow。
        page_tasks = _pending_tasks(st, page_name, None)
        # 上面按 state 时包含 state_id=None 的任务；这里只补充非空 state 的遗漏。当前实现已按页收集，
        # 为避免重复，仅在 page_tasks 中存在且未出现在任何 state tasks 时列出。
        seen_task_ids = {t.get("task_id") for s in states for t in s.get("pending_tasks", [])}
        extra_tasks = [t for t in page_tasks if t.get("task_id") not in seen_task_ids]
        if extra_tasks:
            states.append({
                "kind": "page_tasks",
                "page": page_name,
                "scope_status": page_scope_status(pg),
                "state_id": None,
                "is_current": False,
                "url": pg.get("canonical_url") or pg.get("url") or "",
                "overlay_count": 0,
                "table_count": 0,
                "unknown_control_group_count": 0,
                "discovery_source": {},
                "branch_revisit": {},
                "pending_refs": [],
                "pending_ref_count": 0,
                "pending_tasks": extra_tasks,
                "pending_task_count": len(extra_tasks),
            })
            totals["pending_task_count"] += len(extra_tasks)

        totals["state_count"] += len(states)
        if states:
            pages.append({
                "page": page_name,
                "scope_status": page_scope_status(pg),
                "route": pg.get("canonical_url") or pg.get("url") or "",
                "current_state_id": current_state_id,
                "states": states,
            })

    for flow in st.get("critical_flows", []):
        if not page_filter or any(not step.get("page") or step.get("page") in page_filter
                                  for step in flow.get("steps", [])):
            critical_flows.append({"flow_id": flow.get("flow_id"), "title": flow.get("title"),
                                   "source": flow.get("source"), "status": flow.get("status"),
                                   "steps": [{k: step.get(k) for k in ("step_id", "description", "page", "trigger_ref",
                                                                           "expected", "observed", "branch_key", "source",
                                                                           "status", "evidence", "reason")}
                                             for step in flow.get("steps", [])]})

    for p in st.get("pages", []):
        if page_scope_status(p) != "pending":
            continue
        if page_filter and p.get("name") not in page_filter:
            continue
        scope_candidates.append({
            "page": p.get("name"),
            "url": p.get("canonical_url") or p.get("url") or "",
            "reason": p.get("scope_reason", ""),
            "source": p.get("scope_source") or {},
        })

    return {
        "schema_version": "1.0",
        "usage": ("Select candidates and verify them with scan, tap, js, scroll, or probe. Frontier does not execute actions."
                  if console else "LLM 选择候选后用 scan/tap/js/scroll/probe 主动验证；frontier 本身不执行动作。"),
        "pages": pages,
        "scope_candidates": scope_candidates,
        "post_action_scans_required": post_action_scans,
        "critical_flows": critical_flows,
        "totals": totals,
    }


def cmd_frontier(args):
    """打印 LLM 主动探索候选账本。"""
    from .state import load_pstate
    st = load_pstate(args.session)
    report = build_frontier(st, getattr(args, "pages", None), console=True)
    print(json.dumps(report, ensure_ascii=False, indent=2))

