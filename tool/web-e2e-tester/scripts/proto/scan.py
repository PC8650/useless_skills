# -*- coding: utf-8 -*-
"""命令实现：init / pages / scan / scroll / exclude / note / status"""
import json, os, sys, time
from dcore.browser import init_session
from session_guard import require_session_page
from dcore.session import get_session_meta_file, append_step
from .state import (proto_state_file, proto_workdir, load_pstate, save_pstate,
                    slug, find_page, connect, disconnect, wait_settled,
                    make_state_id, ensure_state, enqueue_state, enqueue_exploration,
                    mark_queue_state, complete_scan_task, complete_scroll_tasks, resolve_exploration, reconcile_tap_tasks,
                    state_coverage, build_coverage, write_coverage)
from .js_scan import SCAN_JS
from .js_tap import TOAST_OBSERVER_JS, EXCLUDE_INJECT_JS, ZONE_SIG_JS
from .scope import normalize_route, page_scope_status


def snapshot_diff(before, after):
    """Return bounded, value-safe structural changes between two scan snapshots.

    This reports observations only; it deliberately does not infer action semantics.
    """
    def keyed(items, key_fn):
        result = {}
        for item in items or []:
            key = key_fn(item)
            if key:
                result[key] = item
        return result

    def compare_collection(before_items, after_items, key_fn, fields):
        old = keyed(before_items, key_fn)
        new = keyed(after_items, key_fn)
        added = [new[k] for k in new.keys() - old.keys()]
        removed = [old[k] for k in old.keys() - new.keys()]
        changed = []
        for key in old.keys() & new.keys():
            changes = {field: {"before": old[key].get(field), "after": new[key].get(field)}
                       for field in fields if old[key].get(field) != new[key].get(field)}
            if changes:
                changed.append({"key": key, "changes": changes})
        return {"added": added, "removed": removed, "changed": changed}

    interactive = compare_collection(
        before.get("interactive"), after.get("interactive"),
        lambda x: x.get("ref"), ("text", "type", "placeholder", "value", "disabled", "role", "href"))
    forms = compare_collection(
        before.get("forms"), after.get("forms"),
        lambda x: "|".join(str(x.get(k) or "") for k in ("path", "label", "type")),
        ("value", "placeholder", "required", "disabled", "readonly", "options"))
    overlays = compare_collection(
        before.get("overlays"), after.get("overlays"),
        lambda x: "|".join(str(x.get(k) or "") for k in ("kind", "title")),
        ("text", "width", "height", "interactiveRefs"))
    tables = compare_collection(
        before.get("tables"), after.get("tables"),
        lambda x: "|".join(str(v or "") for v in (x.get("kind"), x.get("path"), x.get("name"))),
        ("rowCount", "columns", "pagination"))
    old_meta, new_meta = before.get("meta") or {}, after.get("meta") or {}
    meta = {k: {"before": old_meta.get(k), "after": new_meta.get(k)}
            for k in ("url", "title") if old_meta.get(k) != new_meta.get(k)}
    result = {"meta": meta, "interactive": interactive, "forms": forms,
              "overlays": overlays, "tables": tables}
    result["changed"] = bool(meta or any(v["added"] or v["removed"] or v["changed"]
                                         for k, v in result.items() if k != "meta"))
    return result


def cmd_init(args):
    if not args.prefixes:
        print("ERROR: init requires --prefixes")
        sys.exit(1)
    init_session(args.session, args.prefixes, args.browser_path, args.start_url)
    st = load_pstate(args.session)
    st["excludes"] = st.get("excludes") or []
    save_pstate(args.session, st)
    print(f"PROTO: Prototype session ready (state: {proto_state_file(args.session)})")
    print("Next: register pages with pages --add-current, run scan, explore the frontier, then use emit.")


def cmd_pages(args):
    st = load_pstate(args.session)
    # 支持 --remove 移除指定页面
    remove_target = getattr(args, "remove", None)
    if remove_target:
        initial_len = len(st["pages"])
        st["pages"] = [p for p in st["pages"] if p["name"] != remove_target]
        if len(st["pages"]) < initial_len:
            # 清理孤立事件归属
            for ev in st.get("events", []):
                if ev.get("page") == remove_target:
                    ev["page"] = None
            save_pstate(args.session, st)
            print(f"SUCCESS: Removed page from the list: {remove_target}")
        else:
            print(f"WARN: Page to remove was not found: {remove_target}")
        return

    if args.list or not args.add_current:
        print(f"--- Registered prototype pages ({len(st['pages'])}) ---")
        for i, p in enumerate(st["pages"]):
            snap = "snapshot available" if p.get("snapshot_file") and os.path.exists(p["snapshot_file"]) else "no snapshot"
            scope = p.get("scope_status", "included")
            source = p.get("scope_source") or {}
            evidence = f" source={source.get('page','')}:{source.get('ref','')} {source.get('evidence',{}).get('target_text','')}" if source else ""
            reason = f" reason={p.get('scope_reason','')}" if scope != "included" else ""
            print(f"  [{i}] {p['name']} [{scope}] | {(p.get('canonical_url') or p.get('url') or '')[:90]} | {snap} | Events: {len([e for e in st['events'] if e.get('page') == p['name']])}{reason}{evidence}")
        return
    p, browser, page, _, _, cdp_stop = connect(args.session, args.tab)
    try:
        url = page.url
        title = page.title().strip() or args.add_current
        name = args.add_current
        ex = find_page(st, name)
        requested_scope_status = getattr(args, "scope_status", None)
        requested_scope_reason = (getattr(args, "scope_reason", "") or "").strip()
        if requested_scope_status in ("included", "excluded", "jump_target") and not requested_scope_reason:
            print("ERROR: pages --add-current scope decision requires --scope-reason")
            return
        def default_reason(status):
            return {"included":"LLM 根据本轮用户语义范围显式纳入",
                    "excluded":"LLM 根据本轮用户语义范围显式排除",
                    "pending":"等待 LLM 根据本轮语义范围判定"}.get(status, "等待 LLM 根据本轮语义范围判定")
        if ex:
            scope_status = requested_scope_status or ex.get("scope_status", "pending")
            scope_reason = requested_scope_reason or ex.get("scope_reason") or default_reason(scope_status)
            ex["url"] = url; ex["observed_url"] = url; ex["canonical_url"] = url; ex["title"] = title
            ex["scope_status"] = scope_status; ex["scope_reason"] = scope_reason
            if requested_scope_status:
                ex["scope_decision_evidence"] = {"kind": "explicit_scope_decision", "status": scope_status,
                                                  "reason": scope_reason, "source": "pages --add-current", "decided_at": time.time()}
            print(f"SUCCESS: Updated page {name} -> {url[:90]}")
        else:
            # 关键修复：检测是否存在相同 URL 的 "自动:" 前缀页面
            # 若存在，说明之前 tap 自动归入了临时页，现在正式命名，直接重命名并回溯迁移所有历史事件
            auto_merged = False
            norm_url = normalize_route(url)
            for old_p in list(st["pages"]):
                old_u = normalize_route(old_p.get("canonical_url") or old_p.get("url") or "")
                is_candidate = old_p["name"].startswith("自动:") or old_p["name"].startswith("待判定:") or page_scope_status(old_p) == "pending"
                if is_candidate and old_u == norm_url:
                    old_name = old_p["name"]
                    old_p["name"] = name
                    old_p["title"] = title
                    old_p["url"] = url
                    old_p["observed_url"] = url
                    old_p["canonical_url"] = url
                    old_status = old_p.get("scope_status", "pending")
                    scope_status = requested_scope_status or old_status
                    old_p["scope_status"] = scope_status
                    old_p["scope_reason"] = requested_scope_reason or (old_p.get("scope_reason") if scope_status == old_status else default_reason(scope_status)) or default_reason(scope_status)
                    if requested_scope_status:
                        old_p["scope_decision_evidence"] = {"kind": "explicit_scope_decision", "status": scope_status,
                                                              "reason": old_p["scope_reason"], "source": "pages --add-current", "decided_at": time.time()}
                    auto_merged = True
                    migrated_cnt = 0
                    for ev in st.get("events", []):
                        if ev.get("page") == old_name:
                            ev["page"] = name
                            migrated_cnt += 1
                    print(f"SUCCESS: Merged automatic page [{old_name}] into [{name}] and moved {migrated_cnt} events -> {url[:90]}")
                    break

            if not auto_merged:
                scope_status = requested_scope_status or "pending"
                scope_reason = requested_scope_reason or default_reason(scope_status)
                st["pages"].append({"name": name, "url": url, "canonical_url": url, "observed_url": url, "title": title, "snapshot_file": None, "scanned_at": None,
                                    "scope_status": scope_status, "scope_reason": scope_reason,
                                    "scope_decision_evidence": ({"kind": "explicit_scope_decision", "status": scope_status,
                                                                 "reason": scope_reason, "source": "pages --add-current", "decided_at": time.time()}
                                                                if requested_scope_status else None)})
                print(f"SUCCESS: Registered page {name} -> {url[:90]}")
        save_pstate(args.session, st)
    finally:
        disconnect(p, browser, cdp_stop)


def cmd_scope(args):
    """由 LLM 明确登记页面范围状态；不从路径/菜单文案自行推导语义。"""
    st = load_pstate(args.session)
    name = getattr(args, "page", None) or ""
    status = getattr(args, "scope_status", None)
    reason = (getattr(args, "scope_reason", "") or "").strip()
    if status not in ("included", "excluded", "pending", "jump_target"):
        print("ERROR: scope-status must be included, excluded, pending, or jump_target")
        return
    pg = find_page(st, name)
    if not pg:
        print(f"ERROR: Page [{name}] was not found. Register it with pages --add-current first.")
        return
    if not reason:
        print("ERROR: All scope decisions require --scope-reason")
        return
    old_status = page_scope_status(pg)
    if status == "jump_target" and old_status != "pending":
        print("ERROR: Only a pending route candidate can be confirmed as jump_target")
        return
    if status == "jump_target" and not pg.get("scope_source"):
        print("ERROR: jump_target requires an observed navigation source")
        return
    if status == "jump_target" and not pg.get("scope_source", {}).get("evidence"):
        print("ERROR: jump_target requires verifiable navigation evidence")
        return
    pg["scope_status"] = status
    pg["scope_reason"] = reason
    pg["scope_decision_evidence"] = {"kind": "explicit_scope_decision", "from": old_status,
                                     "status": status, "reason": reason,
                                     "source": pg.get("scope_source") or {}, "decided_at": time.time()}
    if status == "excluded":
        pg["scope_decision_evidence"]["source_page"] = name

    if status == "included" and not pg.get("canonical_url"):
        pg["canonical_url"] = pg.get("observed_url") or pg.get("url") or ""
    if status == "excluded":
        for q in st.get("exploration_queue", []):
            if q.get("page") == name and q.get("status") in ("pending", "running"):
                # Excluding a page must not turn its tasks into completed/unreachable facts;
                # keep them superseded with a typed scope decision audit record.
                q["status"] = "superseded"
                q["resolution_reason"] = "scope_status=excluded: " + reason
                q["resolution_evidence"] = {"kind": "explicit_scope_decision", "page": name,
                                             "route": pg.get("canonical_url") or pg.get("url") or ""}
                q["resolved_at"] = time.time()
                q["updated_at"] = time.time()
            elif q.get("kind") == "tap" and q.get("status") in ("pending", "running"):
                target = q.get("target") or {}
                href = target.get("href") or ""
                route = normalize_route(href)
                if route and route == normalize_route(pg.get("canonical_url") or pg.get("url") or ""):
                    # No observed click event exists yet; keep pending until explicit resolve supplies event proof.
                    q["scope_exclusion_candidate"] = {"target_page": name, "href": href,
                                                       "decision": pg.get("scope_decision_evidence")}
    save_pstate(args.session, st)
    write_coverage(args.session, st)
    print(f"SUCCESS: [{name}] scope_status={status} | {pg['scope_reason']}")


def cmd_scan(args):
    st = load_pstate(args.session)
    p, browser, page, _, _, cdp_stop = connect(args.session, args.tab)
    try:
        scan_core(st, page, args)
    finally:
        disconnect(p, browser, cdp_stop)


def scope_interactive_items(st, state_id, interactive_items, overlays):
    """Keep branch ledgers scoped to newly revealed refs and the active overlay subtree."""
    state = (st.get("states") or {}).get(state_id) or {}
    source = state.get("discovery_source") or {}
    parent_id = source.get("source_scan_state_id") or ""
    trigger_ref = str(source.get("trigger_ref") or "")
    parent = (st.get("states") or {}).get(parent_id) or {}
    has_branch_surface = bool(state.get("overlay") or state.get("panel") or state.get("confirmation_overlay")
                              or state.get("overlay_count") or overlays)
    if (not has_branch_surface or not parent_id or parent_id == state_id
            or parent.get("status") != "scanned"):
        return interactive_items, None

    parent_refs = set(parent.get("interactive_refs") or [])
    overlay_refs = {str(ref) for overlay in overlays or []
                    for ref in overlay.get("interactive_refs", []) if ref}
    current_refs = {str(item.get("ref")) for item in interactive_items if item.get("ref")}
    scoped_refs = ((current_refs - parent_refs) | overlay_refs) - {trigger_ref}
    scoped = [item for item in interactive_items if str(item.get("ref") or "") in scoped_refs]
    scope = {"kind": "branch_surface", "parent_state_id": parent_id,
             "trigger_ref": trigger_ref, "refs": sorted(scoped_refs),
             "background_refs_suppressed": len(current_refs - scoped_refs)}
    return scoped, scope


def scan_core(st, page, args):
    check = lambda: require_session_page(args.session, page)
    check()
    if True:
        # 页面身份守卫：显式指定 included 页时，必须停留在其 canonical route；
        # 否则拒绝扫描，避免把错页内容写到目标页面账本。
        requested_name = getattr(args, "page", None)
        if requested_name:
            requested_pg = find_page(st, requested_name)
            if requested_pg and page_scope_status(requested_pg) not in ("included", "jump_target"):
                print(f"ERROR: Cannot scan page [{requested_name}] with scope_status={page_scope_status(requested_pg)}. An explicit included or jump_target decision is required.")
                return
            if requested_pg and page_scope_status(requested_pg) in ("included", "jump_target"):
                decision = requested_pg.get("scope_decision_evidence") or {}
                if decision.get("kind") != "explicit_scope_decision":
                    print(f"ERROR: Cannot scan page [{requested_name}] without explicit scope-decision evidence.")
                    return
                canonical = requested_pg.get("canonical_url") or ""
                if canonical and normalize_route(page.url) != normalize_route(canonical):
                    print("ERROR: Scan blocked because the current page identity does not match.")
                    print(f"  page={requested_name}")
                    print(f"  canonical={canonical}")
                    print(f"  observed={page.url}")
                    print("  Navigate to the registered canonical route before running scan again.")
                    return
        # 1) 注入排除规则与 Toast 观察者与 API hook
        page.evaluate(EXCLUDE_INJECT_JS, st.get("excludes") or [])
        page.evaluate(TOAST_OBSERVER_JS)
        try:
            from dcore.capture import inject_api_hook
            inject_api_hook(page)
        except Exception:
            pass
        wait_settled(page, check=check)
        # 2) 全量快照
        snap = page.evaluate(SCAN_JS, {"refIdentityVersion": st.get("ref_identity_version", 1)})
        check()
        if not snap or not snap.get("meta"):
            print("ERROR: Could not collect a snapshot. The page may not be ready.")
            return
        # 3) 页面登记/匹配
        name = args.page or snap["meta"].get("h1") or snap["meta"].get("title") or "page"
        pg = find_page(st, name)
        previous_snapshot = None
        if pg and getattr(args, "diff", False):
            previous_file = pg.get("snapshot_file")
            if previous_file and os.path.isfile(previous_file):
                try:
                    with open(previous_file, "r", encoding="utf-8") as fp:
                        previous_snapshot = json.load(fp)
                except (OSError, ValueError):
                    previous_snapshot = None
        if not pg:
            pg = {"name": name, "url": snap["meta"]["url"], "observed_url": snap["meta"]["url"],
                  "canonical_url": None, "title": snap["meta"].get("title", name), "snapshot_file": None,
                  "scanned_at": None, "scope_status": "pending",
                  "scope_reason": "scan 自动发现；等待 LLM 根据本轮语义范围判定"}
            st["pages"].append(pg)
        # 与 tap 的前/后态使用相同标准状态签名，确保条件展开后的 scan 归属到对应分支节点。
        # 页面名不进入指纹；同一浏览器可观察状态在 scan/tap 间应得到相同 state_id。
        scan_signature = page.evaluate(ZONE_SIG_JS)
        state_id = make_state_id("", snap["meta"].get("url", ""), snapshot=snap, extra=scan_signature)
        fname = os.path.join(proto_workdir(args.session), f"{slug(name)}__{state_id}.snapshot.json")
        with open(fname, "w", encoding="utf-8") as fp:
            json.dump(snap, fp, ensure_ascii=False)
        pg["snapshot_file"] = fname
        pg.setdefault("snapshot_versions", [])
        if not any(x.get("state_id") == state_id for x in pg["snapshot_versions"]):
            pg["snapshot_versions"].append({"state_id": state_id, "file": fname, "ts": time.time()})
        pg.setdefault("state_ids", [])
        if state_id not in pg["state_ids"]:
            pg["state_ids"].append(state_id)
        pg["scanned_at"] = time.time()
        pg["url"] = snap["meta"]["url"]  # compatibility: latest observed URL
        pg["observed_url"] = snap["meta"]["url"]
        # canonical_url is assigned only by explicit registration/scope approval; scan never changes it.
        pg["current_state_id"] = state_id
        pg["needs_scan"] = False
        interactive_items = [{"ref": x.get("ref"), "text": x.get("text", ""), "href": x.get("href", ""),
                               "tag": x.get("tag", ""), "role": x.get("role", ""), "path": x.get("path", ""),
                               "semantic_owner": x.get("semantic_owner", ""), "discovery_evidence": x.get("discovery_evidence", ""),
                               "kind": x.get("kind", "click"), "action_class": x.get("action_class", "unknown-effect"),
                               "disabled": bool(x.get("disabled"))}
                              for x in snap.get("interactive", []) if x.get("ref")]
        scoped_items, ref_scope = scope_interactive_items(st, state_id, interactive_items, snap.get("overlays", []))
        ledger_items = scoped_items
        state = ensure_state(st, state_id, name, snap["meta"].get("url", ""),
                             status="scanned", snapshot_file=fname,
                             interactive_refs=[x["ref"] for x in ledger_items],
                             interactive_items=ledger_items,
                             observed_interactive_refs=[x["ref"] for x in interactive_items],
                             overlay_inventory=snap.get("overlays", []),
                             overlay_count=len(snap.get("overlays", [])),
                             table_count=len(snap.get("tables", [])),
                             unknown_control_group_count=len(snap.get("paginations", [])),
                             discovered_frames=snap.get("frames", []),
                             discovered_shadow_roots=snap.get("shadow_roots", []),
                             interactive_discovery=snap.get("meta", {}).get("interactive_discovery", {}),
                             scan_meta={k: snap.get("meta", {}).get(k) for k in ("scroll_scan_truncated", "control_group_scan_truncated", "pagination_scan_truncated")})
        state["status"] = "scanned"
        state["scan_count"] = int(state.get("scan_count", 0)) + 1
        state["scan_generation"] = int(state.get("scan_generation", 0)) + 1
        state["scanned_at"] = time.time()
        state["interactive_items"] = ledger_items
        state["ref_scope"] = ref_scope
        refs = [x["ref"] for x in ledger_items if not x["disabled"]]
        # Stable refs make same-state rescans idempotent; only vanished refs in this exact state are superseded.
        discovery=snap.get("meta",{}).get("interactive_discovery",{})
        discovery_complete=not (discovery.get("candidate_truncated") or discovery.get("dom_scan_truncated"))
        reconcile_tap_tasks(st, name, state_id, refs, state["scan_generation"], complete=discovery_complete)
        covered = set(state.get("covered_refs", []))
        state["covered_refs"] = [ref for ref in state.get("covered_refs", []) if ref in refs]
        covered.intersection_update(refs)
        state["uncovered_refs"] = [ref for ref in refs if ref not in covered]
        state["unreachable_refs"] = [{"ref": x["ref"], "reason": "disabled at scan"}
                                      for x in ledger_items if x["disabled"]]
        state["ref_scope"] = ref_scope
        for element in ledger_items:
            ref = element.get("ref")
            if ref and not element["disabled"] and ref not in covered:
                enqueue_exploration(st, "tap", name, state_id,
                                    {"ref": ref, "text": element.get("text", ""), "href": element.get("href", ""),
                                     "kind": element.get("kind", "click")},
                                    "interactive ref pending", 100)
        state["exploration_candidates"] = {
            "overlays": len(snap.get("overlays", [])),
            "unknown_control_groups": len(snap.get("paginations", [])),
            "scroll_containers": len(snap.get("containers", [])),
            "frames": len(snap.get("frames", [])),
            "shadow_roots": len(snap.get("shadow_roots", [])),
        }
        # Internal overlay refs are ordinary interactive refs; keep them pending until individually tapped.
        for index, group in enumerate(snap.get("paginations", [])):
            enqueue_exploration(st, "control_group", name, state_id,
                                {"index": index, "kind": group.get("kind", "unknown-control-group"),
                                 "control_refs": group.get("controlRefs", []), "axis": group.get("axis", "unknown")},
                                "控件簇语义未知；逐个在授权边界内操作并比较前后状态，未经差分验证不得认定为分页/筛选", 60)
        for index, container in enumerate(snap.get("containers", [])):
            if container.get("scrollableX") or container.get("scrollableY"):
                can_x = bool(container.get("scrollableX"))
                can_y = bool(container.get("scrollableY"))
                enqueue_exploration(st, "scroll", name, state_id,
                                    {"index": index, "ref": container.get("ref"), "path": container.get("path"),
                                     "tag": container.get("tag", ""),
                                     "axis": "both" if can_x and can_y else ("x" if can_x else "y"),
                                     "scrollableX": can_x, "scrollableY": can_y},
                                    "可滚动容器需滚动触发并重新 scan", 70)
        for index, frame in enumerate(snap.get("frames", [])):
            enqueue_exploration(st, "frame", name, state_id,
                                {"index": index, "src": frame.get("src")},
                                "frame 需按白名单/授权规则单独扫描", 80)
        for index, shadow in enumerate(snap.get("shadow_roots", [])):
            enqueue_exploration(st, "shadow", name, state_id,
                                {"index": index, "host": shadow.get("host")},
                                "shadow root 需嵌套扫描", 80)
        mark_queue_state(st, state_id, "completed")
        complete_scan_task(st, name, snap["meta"].get("url", ""), state_id)
        complete_scroll_tasks(st, name, state_id)
        save_pstate(args.session, st)
        coverage_path = write_coverage(args.session, st)
        # 4) 回显摘要
        m = snap["meta"]
        print(f"SUCCESS: Captured page snapshot [{name}]")
        if getattr(args, "diff", False):
            if previous_snapshot is None:
                print("  Diff: No previous snapshot is available.")
            else:
                diff = snapshot_diff(previous_snapshot, snap)
                print("  Observed differences (no interaction semantics inferred):")
                print(json.dumps(diff, ensure_ascii=False, separators=(",", ":")))
        print(f"  URL: {m['url'][:100]}")
        print(f"  Title: {m.get('title','')} | Breadcrumbs: {snap.get('breadcrumb','') or '(none)'}")
        print(f"  Text blocks: {len(snap['texts'])} | Forms: {len(snap['forms'])} | Tables: {len(snap['tables'])} | Unclassified control groups: {len(snap['paginations'])} | Visible overlays: {len(snap['overlays'])} | Interactive elements: {snap.get('interactiveCount', 0)}")
        if snap["tables"]:
            for t in snap["tables"]:
                cols = " | ".join(c["title"] for c in t["columns"])
                print(f"  Table ({t['kind']}): {t['rowCount']} rows x {len(t['columns'])} columns | Checkbox column: {'yes' if t.get('checkboxColumn') else 'no'}")
                print(f"    Columns: {cols[:180]}")
        for pg2 in snap["paginations"]:
            print(f"  Unverified control group: axis={pg2.get('axis','unknown')} count={pg2.get('count',0)} refs={pg2.get('controlRefs',[])[:12]}; compare before and after interaction.")
        for f in snap["forms"]:
            opts = (" Options: " + " / ".join(o["text"] for o in f.get("options", [])[:20])) if f.get("options") else ""
            print(f"  Form field: {f.get('label','') or '(unnamed)'} [{f.get('type')}] value={f.get('value','')!r} placeholder={f.get('placeholder','')!r}{opts}")
        if snap["overlays"]:
            for o in snap["overlays"]:
                print(f"  Visible overlay: [{o['kind']}] {o.get('title','')} width={o.get('width')}")
        if snap["nonDom"]:
            print(f"  Non-DOM content (crop is supported): {snap['nonDom']}")
        if snap["assets"]:
            print(f"  Image assets: {len(snap['assets'])} (emit archives URLs, not screenshots)")
        if snap["excluded"]:
            print(f"  Excluded regions: {len(snap['excluded'])}")
        top_colors = sorted(snap["tokens"]["colors"].items(), key=lambda kv: -kv[1])[:8]
        print(f"  Most frequent colors: {top_colors}")
        iv = snap["interactive"]
        print("  --- Interactive elements (stable ref pN; use tap --ref N) ---")
        for e in iv[:150]:
            dis = " [禁用]" if e["disabled"] else ""
            print(f"  {e['ref']} <{e['tag']}{('/'+e['type']) if e['type'] else ''}> \"{e['text'] or e['placeholder']}\"{dis}")
        if len(iv) > 150:
            print(f"  ... See the snapshot for the remaining {len(iv)-150} elements.")
        append_step(args.session, "main", "proto_scan", f"原型快照 [{name}]: 可交互 {snap.get('interactiveCount',0)} 个", m["url"])


def scroll_selector_for_task(target):
    ref = str((target or {}).get("ref") or "")
    if not ref:
        raise ValueError("scroll task has no stable container ref")
    return f'[data-proto-id="{ref}"]'


def cmd_scroll(args):
    st = load_pstate(args.session)
    p, browser, page, _, _, cdp_stop = connect(args.session, args.tab)
    try:
        target_task = next((q for q in st.get("exploration_queue", [])
                            if q.get("task_id") == getattr(args, "task_id", "")
                            and q.get("kind") == "scroll" and q.get("status") == "pending"), None) if getattr(args, "task_id", "") else None
        target = (target_task or {}).get("target") or {}
        target_ref = str(target.get("ref") or "")
        if target_task:
            running_scrolls = [q for q in st.get("exploration_queue", [])
                               if q.get("kind") == "scroll" and q.get("page") == target_task.get("page")
                               and q.get("status") == "running" and q.get("task_id") != target_task.get("task_id")]
            if running_scrolls:
                print("ERROR: A scroll task is awaiting a follow-up scan. Run scan before moving to another container.")
                return
        try:
            selector = args.selector or (scroll_selector_for_task(target) if target_task else None)
        except ValueError as exc:
            print(f"ERROR: {exc}. Run scan again.")
            return
        if target_task:
            matched = page.evaluate("([s,ref,tag])=>{var xs=[...document.querySelectorAll(s)];if(xs.length!==1)return false;var e=xs[0];return e.getAttribute('data-proto-id')===ref&&(!tag||e.tagName.toLowerCase()===tag.split('.')[0]);}", [selector, target_ref, target.get("tag", "")])
            if not matched:
                print("ERROR: The scroll task ref does not uniquely match its container. The task is still pending; run scan again.")
                return
        before_scroll = page.evaluate("s=>{var e=s?document.querySelector(s):(document.scrollingElement||document.documentElement);return e?{top:e.scrollTop,left:e.scrollLeft,height:e.scrollHeight,width:e.scrollWidth,clientHeight:e.clientHeight,clientWidth:e.clientWidth}:null;}", selector)
        axis = target.get("axis") or getattr(args, "axis", "y")
        if selector:
            page.evaluate("([s,a])=>{var e=document.querySelector(s); if(e){if(a==='x'||a==='both')e.scrollLeft=e.scrollWidth; if(a==='y'||a==='both')e.scrollTop=e.scrollHeight;}}", [selector, axis])
        if target_task is not None:
            target_task.setdefault("target", {})["scroll_before"] = before_scroll
        if not selector:
            page.evaluate("() => { var e=document.scrollingElement||document.documentElement; e.scrollTo(0, %s); }" % ("document.scrollingElement.scrollHeight" if (args.to or "bottom") == "bottom" else "0"))
        wait_settled(page, check=lambda: require_session_page(args.session, page))
        url = require_session_page(args.session, page)
        matched = [pg for pg in st.get("pages", []) if url.startswith((pg.get("url") or "").rstrip("/"))]
        pg = max(matched, key=lambda x: len((x.get("url") or "").rstrip("/"))) if matched else None
        page_name = pg.get("name", "") if pg else ""
        resolved = 0
        requested_task_id = getattr(args, "task_id", "")
        for task in st.get("exploration_queue", []):
            if task.get("kind") != "scroll" or task.get("status") != "pending":
                continue
            if task is not target_task:
                continue
            if not requested_task_id:
                continue  # 一次滚动不能证明该页全部滚动候选都已遍历
            if page_name and task.get("page") != page_name:
                continue
            before = (target_task or {}).get("target", {}).get("scroll_before")
            after = page.evaluate("([s,a])=>{var e=s?document.querySelector(s):(document.scrollingElement||document.documentElement);return e?{top:e.scrollTop,left:e.scrollLeft,height:e.scrollHeight,width:e.scrollWidth,clientHeight:e.clientHeight,clientWidth:e.clientWidth}:null;}", [selector, axis])
            if not before or not after or before == after:
                print("ERROR: Scroll produced no observable difference. The task is still pending.")
                continue
            task["status"] = "running"
            task["resolution_reason"] = "scroll range changed; follow-up scan required before completion"
            task["scroll_before"] = before
            task["scroll_after"] = after
            task["scroll_executed_at"] = time.time()
            task["updated_at"] = time.time()
            resolved += 1
        if pg:
            pg["needs_scan"] = True
            enqueue_exploration(st, "scan_state", page_name, pg.get("current_state_id", ""),
                                {"url": url, "after_scroll": True, "selector": selector,
                                 "scroll_task_id": requested_task_id},
                                "scroll/lazy/virtual content must be rescanned", 35)
            save_pstate(args.session, st)
            write_coverage(args.session, st)
        print(f"SUCCESS: Scroll settled; tasks resolved={resolved}. Run scan again for lazy-loaded or virtual lists.")
    finally:
        disconnect(p, browser, cdp_stop)


def cmd_exclude(args):
    st = load_pstate(args.session)
    rule = args.rule
    if not rule:
        print("ERROR: exclude requires --rule, such as css:.demo-mark or a text pattern")
        sys.exit(1)
    kind = "css" if rule.startswith("css:") else "text"
    if kind == "css":
        val = rule[4:]
    elif rule.startswith("text:"):
        val = rule[5:]
    else:
        val = rule
    st.setdefault("excludes", []).append({"kind": kind, "rule": val, "source": args.source or "中途追加", "added_at": time.time()})
    save_pstate(args.session, st)
    print(f"SUCCESS: Registered exclusion [{kind}] {val} (source: {args.source or 'added during exploration'}). It applies on the next scan.")
    print(f"  Exclusion rules ({len(st['excludes'])}): {[e['rule'] for e in st['excludes']]}")


def cmd_note(args):
    st = load_pstate(args.session)
    st.setdefault("notes", []).append({
        "page": args.page or "", "title": args.title or "批注", "content": args.text or "", "ts": time.time(),
    })
    save_pstate(args.session, st)
    print(f"SUCCESS: Registered annotation (page={args.page}, title={args.title}, {len(args.text or '')} characters). emit writes it under annotations/.")


def cmd_resolve(args):
    st = load_pstate(args.session)
    status = args.resolve_status or "unreachable"
    proof = getattr(args, "proof", None)
    try:
        item = resolve_exploration(st, args.task_id, status, args.reason or "", evidence=proof)
    except ValueError as exc:
        print(f"ERROR: {getattr(exc, 'console_message', str(exc))}")
        return
    if not item:
        print(f"ERROR: Exploration task not found: {args.task_id}")
        return
    save_pstate(args.session, st)
    print(f"SUCCESS: Exploration task {args.task_id} -> {status}")
    if item.get("resolution_reason"):
        print(f"  Reason: {item['resolution_reason']}")


def cmd_coverage(args):
    st = load_pstate(args.session)
    report = build_coverage(st, console=True)
    path = write_coverage(args.session, st)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"coverage.json: {path}")


def cmd_status(args):
    st = load_pstate(args.session)
    meta_exists = os.path.exists(get_session_meta_file(args.session))
    cov = build_coverage(st, console=True)
    print(f"Session: {args.session} | Browser metadata: {'present' if meta_exists else 'missing (session closed)'}")
    print(f"Pages: {len(st['pages'])} | States: {cov['totals']['state_count']} | Exclusions: {len(st['excludes'])} | Events: {len(st['events'])} | Annotations: {len(st['notes'])}")
    print(f"Coverage: interactive {cov['totals']['interactive_covered']}/{cov['totals']['interactive_total']} | Uncovered refs: {cov['totals']['uncovered_ref_count']} | Unreachable refs: {cov['totals']['unreachable_ref_count']} | Pending tasks: {cov['totals']['pending_tasks']} | Ready to emit: {cov['ready_to_emit']}")
    for reason in cov["blocking_reasons"][:30]:
        print(f"  COVERAGE GAP: {reason}")
    for e in st.get("excludes", []):
        print(f"  Exclusion [{e['kind']}] {e['rule']} (source: {e.get('source','')})")
