# -*- coding: utf-8 -*-
"""LLM-authored critical workflow ledger for prototype exploration."""
import time
import re

FLOW_STATUSES = {"planned", "in_progress", "verified", "unresolved", "blocked", "not_applicable"}
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$")


def _validate_id(value, label):
    value = str(value or "").strip()
    if not _ID_RE.match(value):
        raise ValueError(f"{label} must be 1-80 characters, start with a letter or digit, and contain only letters, digits, or _ . : -")
    return value


def register_flow(st, flow_id, title, source, page="", trigger_ref="", expected=""):
    """Register one LLM-identified business workflow; idempotent by flow_id."""
    flow_id = _validate_id(flow_id, "flow-id")
    title = str(title or "").strip()
    source = str(source or "").strip()
    if not title or not source:
        raise ValueError("Registering a critical flow requires --title and --source")
    flows = st.setdefault("critical_flows", [])
    existing = next((x for x in flows if x.get("flow_id") == flow_id), None)
    if existing:
        if existing.get("title") != title or existing.get("source") != source:
            raise ValueError("The flow ID already has a different title or source. Update its steps without overriding its identity.")
        return existing, False
    flow = {
        "flow_id": flow_id, "title": title, "source": source,
        "status": "planned", "created_at": time.time(), "updated_at": time.time(),
        "steps": [],
    }
    st["critical_flows"].append(flow)
    if page or trigger_ref or expected:
        add_flow_step(st, flow_id, "step-1", "首个关键动作/结果", page=page,
                      trigger_ref=trigger_ref, expected=expected)
    return flow, True


def add_flow_step(st, flow_id, step_id, description, page="", trigger_ref="", expected="", branch_key="", source=""):
    flow_id = _validate_id(flow_id, "flow-id")
    step_id = _validate_id(step_id, "step-id")
    flow = next((x for x in st.setdefault("critical_flows", []) if x.get("flow_id") == flow_id), None)
    if not flow:
        raise ValueError(f"Critical flow not found: {flow_id}")
    description = str(description or "").strip()
    if not description:
        raise ValueError("A flow step requires --description")
    for step in flow.setdefault("steps", []):
        if step.get("step_id") == step_id:
            identity = (step.get("description"), step.get("page"), step.get("trigger_ref"), step.get("expected"),
                        step.get("branch_key", ""), step.get("source", ""))
            proposed = (description, page or "", trigger_ref or "", expected or "", branch_key or "", source or "")
            if identity != proposed:
                raise ValueError("The step ID already has a different definition. Refusing to overwrite it.")
            return step, False
    step = {
        "step_id": step_id, "description": description, "page": str(page or "").strip(),
        "trigger_ref": str(trigger_ref or "").strip(), "expected": str(expected or "").strip(),
        "branch_key": str(branch_key or "").strip(), "source": str(source or "").strip(),
        "observed": "", "status": "planned", "evidence": [], "reason": "",
        "created_at": time.time(), "updated_at": time.time(),
    }
    flow["steps"].append(step)
    flow["updated_at"] = time.time()
    return step, True


def evidence_ref_errors(st, evidence_items):
    event_ids = {str(ev.get("event_id") or "") for ev in st.get("events", [])}
    state_ids = set((st.get("states") or {}).keys())
    errors = []
    for ref in evidence_items:
        kind, sep, value = ref.partition(":")
        if not sep or not value:
            errors.append(ref)
        elif kind == "event" and value not in event_ids:
            errors.append(ref)
        elif kind == "state" and value not in state_ids:
            errors.append(ref)
        elif kind == "snapshot" and not value:
            errors.append(ref)
        elif kind not in ("event", "state", "snapshot"):
            errors.append(ref)
    return errors


def _validate_evidence_refs(st, evidence_items):
    errors = evidence_ref_errors(st, evidence_items)
    if errors:
        raise ValueError("Invalid or missing evidence references: " + ", ".join(errors) + ". Event and state IDs must exist in the current session ledger.")


def update_flow_step(st, flow_id, step_id, status, evidence="", reason="", observed=""):
    flow_id = _validate_id(flow_id, "flow-id")
    step_id = _validate_id(step_id, "step-id")
    if status not in FLOW_STATUSES:
        raise ValueError("Invalid flow step status")
    flow = next((x for x in st.setdefault("critical_flows", []) if x.get("flow_id") == flow_id), None)
    if not flow:
        raise ValueError(f"Critical flow not found: {flow_id}")
    step = next((x for x in flow.get("steps", []) if x.get("step_id") == step_id), None)
    if not step:
        raise ValueError(f"Flow step not found: {flow_id}/{step_id}")
    evidence_items = [str(x).strip() for x in (evidence or "").split(",") if str(x).strip()]
    reason = str(reason or "").strip()
    observed = str(observed or "").strip()
    if status == "verified" and not (observed or step.get("observed")):
        raise ValueError("verified requires an actual observation in --observed; expected is not a result")
    if status == "verified" and not (evidence_items or step.get("evidence")):
        raise ValueError("verified requires --evidence (event:<event-id>, state:<state-id>, or snapshot:<path>)")
    if status == "verified":
        _validate_evidence_refs(st, evidence_items or step.get("evidence", []))
    if status in ("unresolved", "blocked", "not_applicable") and not reason:
        raise ValueError(f"{status} requires --reason to explain the gap, blocker, or inapplicability")
    if evidence_items:
        step["evidence"] = list(dict.fromkeys(step.get("evidence", []) + evidence_items))
    step["status"] = status
    if observed:
        step["observed"] = observed
    step["reason"] = reason
    step["updated_at"] = time.time()
    flow["updated_at"] = time.time()
    statuses = [s.get("status") for s in flow.get("steps", [])]
    if statuses and all(x in ("verified", "not_applicable") for x in statuses):
        flow["status"] = "verified" if all(x == "verified" for x in statuses) else "in_progress"
    elif any(x in ("in_progress", "verified") for x in statuses):
        flow["status"] = "in_progress"
    elif any(x == "blocked" for x in statuses):
        flow["status"] = "blocked"
    elif any(x == "unresolved" for x in statuses):
        flow["status"] = "unresolved"
    else:
        flow["status"] = "planned"
    return step


def flow_summary(st):
    """Return compact workflow ledger for frontier/coverage and CLI output."""
    result = []
    for flow in st.get("critical_flows", []):
        steps = []
        for step in flow.get("steps", []):
            steps.append({k: step.get(k) for k in (
                "step_id", "description", "page", "trigger_ref", "expected", "observed", "branch_key",
                "source", "status", "evidence", "reason")})
        result.append({"flow_id": flow.get("flow_id"), "title": flow.get("title"),
                       "source": flow.get("source"), "status": flow.get("status"), "steps": steps})
    return result


def cmd_flow(args):
    from .state import load_pstate, save_pstate
    st = load_pstate(args.session)
    action = args.flow_action
    try:
        if action == "register":
            has_description = bool(args.description)
            flow, created = register_flow(st, args.flow_id, args.title, args.source,
                                          page=(args.page or "") if not has_description else "",
                                          trigger_ref=(f"p{args.ref}" if args.ref is not None else "") if not has_description else "",
                                          expected=(args.expected or "") if not has_description else "")
            if has_description:
                add_flow_step(st, flow["flow_id"], args.step_id or "step-1", args.description,
                          page=args.page or "", trigger_ref=f"p{args.ref}" if args.ref is not None else "",
                          expected=args.expected or "", branch_key=args.branch_key or "", source=args.step_source or "")
            save_pstate(args.session, st)
            print(f"SUCCESS: {'Registered' if created else 'Found existing'} critical flow {flow['flow_id']} [{flow['status']}]")
        elif action == "add-step":
            step, created = add_flow_step(st, args.flow_id, args.step_id, args.description,
                                          page=args.page or "", trigger_ref=f"p{args.ref}" if args.ref is not None else "",
                                          expected=args.expected or "", branch_key=args.branch_key or "",
                                          source=args.step_source or "")
            save_pstate(args.session, st)
            print(f"SUCCESS: {'Registered' if created else 'Found existing'} step {args.flow_id}/{step['step_id']} [{step['status']}]")
        elif action == "update":
            step = update_flow_step(st, args.flow_id, args.step_id, args.flow_status,
                                    evidence=args.evidence or "", reason=args.reason or "",
                                    observed=args.observed or "")
            save_pstate(args.session, st)
            print(f"SUCCESS: Step {args.flow_id}/{step['step_id']} -> {step['status']}")
        else:
            print(__import__("json").dumps(flow_summary(st), ensure_ascii=False, indent=2))
    except ValueError as exc:
        print(f"ERROR: {exc}")
