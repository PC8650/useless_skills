# -*- coding: utf-8 -*-
"""命令实现：tap（触发交互 + 自动观察 + 可逆还原 + 状态变化卡片）"""
import json, re, time
from dcore.session import append_step
from dcore.observe import OBSERVE_ELEMENT_JS, geometry_evidence_summary
from .state import (load_pstate, save_pstate, connect, disconnect, wait_settled, dedup_events, event_id,
                    make_state_id, ensure_state, enqueue_exploration, record_tap_task_completion)
from .scope import find_page_for_url, normalize_route, page_scope_status, register_scope_candidate
from .js_tap import (TOAST_OBSERVER_JS, EXCLUDE_INJECT_JS, OVERLAY_JS, ZONE_SIG_JS,
                     FIND_REF_JS, PANEL_JS, PANEL_PRE_JS, STATE_SNAPSHOT_JS, STATE_RESTORE_JS, GRID_MARK_JS,
                     CONFIRM_DIALOG_JS)


def overlay_signature(item):
    if not item:
        return None
    buttons = tuple((b.get("text"), b.get("primary")) for b in item.get("buttons", []))
    return (item.get("kind"), item.get("title"), item.get("text"), item.get("width"),
            tuple(item.get("fieldLabels", [])), buttons)


def overlay_changed(before, after):
    return overlay_signature(before) != overlay_signature(after)


def classify_action(info, action):
    """按操作原语给风险候选分类；仅凭文案不推断业务副作用。"""
    if info.get("disabled"):
        return "disabled_probe"
    if action == "hover":
        return "read_only"
    if action == "fill":
        return "reversible_candidate"  # 输入可能触发联动/请求，不能保证无副作用
    if info.get("tag") == "a" and info.get("href"):
        return "navigation_candidate"
    if info.get("tag") == "input" and info.get("type") in ("checkbox", "radio"):
        return "selection_candidate"
    if info.get("role") in ("tab", "option"):
        return "selection_candidate"
    if info.get("action_class") == "confirmation_candidate":
        return "confirmation_candidate"
    if info.get("form_submit"):
        return "submit_candidate"
    return "unknown-effect"


def classify_observation(info, act, route_changed, overlay, panel, toasts, zones):
    """将可观察状态差分归纳为通用语义类别；不依赖业务文案或组件库名。"""
    zones = zones or {}
    evidence = [k for k, v in zones.items() if v]
    if route_changed:
        return "navigation", ["route_changed"], ["route"]
    if overlay is not None or zones.get("overlays"):
        return "overlay_open", (["overlay"] + evidence), ["overlay"]
    if panel:
        return "panel_open", (["panel"] + evidence), ["panel"]
    if act == "fill":
        return "form_input", (["action_fill"] + evidence), ["form"]
    if zones.get("formValues"):
        return "form_change", evidence, ["form"]
    if zones.get("pagination") or zones.get("summary"):
        return "list_refresh", evidence, ["list"]
    if zones.get("tableFirstRowDigest") or zones.get("tables") or zones.get("tableCount") or zones.get("tablesTruncated"):
        return "table_change", evidence, ["table"]
    if zones.get("locatedRows"):
        return "selection_change", evidence, ["selection"]
    if zones.get("scroll"):
        return "scroll_change", evidence, ["scroll"]
    if zones.get("controls") or zones.get("controlCount") or zones.get("visibleNodeCount") or zones.get("visibleShape") or zones.get("stickies"):
        return "structure_change", evidence, ["structure"]
    if zones.get("textHead") or zones.get("textLen") or zones.get("bodyDigest"):
        return "content_change", evidence, ["content"]
    if toasts:
        return "toast", ["toast"], ["feedback"]
    return "none", [], []


def cmd_tap(args):
    st = load_pstate(args.session)
    p, browser, page, _, _, cdp_stop = connect(args.session, args.tab)
    try:
        tap_core(st, page, args)
    finally:
        disconnect(p, browser, cdp_stop)


def record_failed_tap(st, page, args, status, error, ref=None):
    """Persist a failed candidate attempt so unreachable proof can cite it."""
    page_record = find_page_for_url(st.get("pages", []), page.url, exact=True)
    page_name = (page_record or {}).get("name", "")
    ev = {"event_id": "", "page": page_name, "ref": ref or f"p{args.ref}",
          "action": getattr(args, "action", None) or "click", "status": status,
          "attempt_failed": True,
          "error": str(error)[:500], "url_before": page.url, "url_after": page.url,
          "parent_state": (page_record or {}).get("current_state_id", ""),
          "ts": time.time()}
    ev["event_id"] = event_id(ev)
    st.setdefault("events", []).append(ev)
    st["events"], _ = dedup_events(st["events"])
    save_pstate(args.session, st)


def tap_core(st, page, args):
    from session_guard import require_session_page
    check = lambda: require_session_page(args.session, page)
    check()
    if True:
        page.evaluate(EXCLUDE_INJECT_JS, st.get("excludes") or [])
        page.evaluate(TOAST_OBSERVER_JS)
        try:
            from dcore.capture import inject_api_hook
            inject_api_hook(page)
        except Exception:
            pass
        sel = f'[data-proto-id="p{args.ref}"]'
        info = page.evaluate(FIND_REF_JS, sel)
        if not info:
            record_failed_tap(st, page, args, "ref_missing", "目标 ref 在当前白名单页 DOM 中不存在；重新 scan 后重试")
            print(f"ERROR: Ref p{args.ref} is not available. The route or DOM may have changed; run scan again before tap.")
            return {"ok": False, "status": "ref_missing", "ref": f"p{args.ref}", "url": page.url}
        if info["disabled"] and args.action != "hover":
            print("WARN: The element is disabled. Continuing as requested.")
        try:
            geometry_observation = page.evaluate(OBSERVE_ELEMENT_JS, sel, 3)
            geometry_evidence = geometry_evidence_summary(geometry_observation)
        except Exception as geometry_error:
            geometry_evidence = {"status": "unknown", "reason": type(geometry_error).__name__}
        url_before = page.url
        page.evaluate("() => { if (window.__protoToastLog) window.__protoToastLog.length = 0; }")
        sig_before = page.evaluate(ZONE_SIG_JS)
        snapshot_before = page.evaluate(STATE_SNAPSHOT_JS)
        pre_state_id = make_state_id("", url_before, extra=sig_before)
        ensure_state(st, pre_state_id, "", url_before, status="observed", signature=sig_before)
        page.evaluate(GRID_MARK_JS)  # 为未经 scan 的页面补打网格标记（已知适配器 + 表头/行结构通用识别）
        overlay_before = page.evaluate(OVERLAY_JS)
        page.evaluate(PANEL_PRE_JS)  # 仅用于动作后确认新增、真实可见的交互面板
        # 执行动作
        loc = page.locator(sel)
        act = args.action or ("fill" if info["kind"] != "click" else "click")
        err = None
        try:
            check()
            if act == "fill":
                loc.fill(args.text or "", timeout=3000)
            elif act == "hover":
                loc.hover(timeout=3000)
            else:
                loc.click(timeout=3000)
        except PermissionError:
            raise
        except Exception as e1:
            check()
            # JS 点击兜底（teleport 浮层遮挡等场景）
            try:
                if act == "fill":
                    page.evaluate("([s,t])=>{var e=document.querySelector(s);e.focus();e.value=t;e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));}", [sel, args.text or ""])
                else:
                    page.evaluate("(s)=>document.querySelector(s).click()", sel)
            except Exception as e2:
                err = f"{type(e1).__name}: {e1}; JS兜底失败: {type(e2).__name}: {e2}"
        if err:
            record_failed_tap(st, page, args, "action_failed", err, ref=info.get("ref") or f"p{args.ref}")
            print(f"ERROR: tap failed: {err}")
            return {"ok": False, "status": "action_failed", "ref": f"p{args.ref}", "error": err, "url": page.url}
        check()
        wait_settled(page, check=check)
        # 异步渲染保护：动作触发后做一次通用微等待，确保异步微任务与 DOM 渲染完全收敛
        try:
            page.wait_for_timeout(200)
        except Exception:
            pass
        # 观察
        check()
        toasts = page.evaluate("() => window.__protoToastLog || []")
        overlay_current = page.evaluate(OVERLAY_JS)
        has_overlay_change = overlay_changed(overlay_before, overlay_current)
        overlay = overlay_current if has_overlay_change else None
        confirmation_result = None
        confirmation_overlay = overlay_before if info.get("confirmation_candidate") else None
        reverted = None
        if info.get("confirmation_candidate") and overlay_before:
            confirmation_result = {"clicked": True, "text": info.get("text", ""), "source": "scanned confirmation_candidate"}
            reverted = "confirmed"
        if overlay and not info.get("confirmation_candidate") and overlay.get("kind") in ("message-box", "alertdialog", "confirmation"): 
            confirmation_overlay = overlay
            try:
                check()
                confirmation_result = page.evaluate(CONFIRM_DIALOG_JS)
                if confirmation_result.get("clicked"):
                    wait_settled(page, check=check)
                    page.wait_for_timeout(250)
                    check()
                    toasts = page.evaluate("() => window.__protoToastLog || []")
                    overlay = page.evaluate(OVERLAY_JS)
                    reverted = "confirmed"
                else:
                    reverted = "confirm-failed"
            except PermissionError:
                raise
            except Exception as exc:
                check()
                confirmation_result = {"clicked": False, "error": str(exc)[:300]}
                reverted = "confirm-failed"
        check()
        sig_after = page.evaluate(ZONE_SIG_JS)
        try:
            apis = page.evaluate("() => (window.__apiLog || []).map(function(a){return a.method + ' ' + a.url}).slice(-10)")
        except Exception:
            apis = []
        # 面板要素捕获（下拉/级联/菜单/日期面板：形态与样式事实，选项仅为原型预设样本，非业务枚举）
        panel = page.evaluate(PANEL_JS)
        # 新显露控件/DOM 形状/语义浮层代表条件分支；保留现场供后续 scan 登记新 ref。
        branch_exposed = bool(panel) or has_overlay_change or bool(confirmation_result and confirmation_result.get("clicked")) or sig_before != sig_after
        panel_closed = None
        if panel and not args.no_revert and not branch_exposed:
            try:
                # 再点触发元素收起（select 点击切换开合）；未关则 Escape 兜底
                page.evaluate("(s)=>{var e=document.querySelector(s); if(e) e.click();}", sel)
                page.wait_for_timeout(250)
                if page.evaluate(PANEL_JS):
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(200)
                    panel_closed = "escaped" if not page.evaluate(PANEL_JS) else "close-failed"
                else:
                    panel_closed = "toggled-closed"
            except Exception:
                panel_closed = "close-error"
        elif panel:
            panel_closed = "kept(--no-revert)" if args.no_revert else "kept-for-branch-scan"
        # hover 态样式捕获（--action hover 时元素处于 :hover 激活态，computedStyle 即 hover 期真实值）
        hover_style = None
        if act == "hover":
            try:
                hover_style = page.evaluate("""(s) => {
                    var e = document.querySelector(s);
                    if (!e) return null;
                    var st = getComputedStyle(e);
                    return { color: st.getPropertyValue('color'), 'background-color': st.getPropertyValue('background-color'),
                             border: st.getPropertyValue('border'), 'box-shadow': st.getPropertyValue('box-shadow').slice(0, 80),
                             opacity: st.getPropertyValue('opacity'), 'text-decoration': st.getPropertyValue('text-decoration') };
                }""", sel)
            except Exception:
                hover_style = None
        # 可逆还原
        if overlay and not (confirmation_result and confirmation_result.get("clicked")):
            if not args.no_revert and not branch_exposed:
                try:
                    page.evaluate("""() => {
                        var cands = [];
                        [].slice.call(document.querySelectorAll('.el-overlay')).forEach(function(ov){
                            if (getComputedStyle(ov).display === 'none') return;
                            var bs = [].slice.call(ov.querySelectorAll('button')).filter(function(b){ return b.offsetParent !== null; });
                            var pri = bs.filter(function(b){ return ['取消','关 闭','关闭','Cancel','Close'].indexOf(b.innerText.trim()) >= 0; });
                            if (pri.length) { cands.push(pri[0]); return; }
                            var x = ov.querySelector('.el-dialog__headerbtn,.el-drawer__close-btn');
                            if (x) cands.push(x);
                        });
                        if (cands.length) { cands[0].click(); return 'closed'; } return 'no-close-btn';
                    }""")
                    page.wait_for_timeout(350)
                    reverted = "auto-closed"
                    overlay_after = page.evaluate(OVERLAY_JS)
                    if overlay_after:
                        reverted = "close-failed(仍可见)"
                except Exception:
                    reverted = "close-error"
        route_changed = sig_before.get("url") != sig_after.get("url")
        restore_result = None
        # 页面未发生路由切换时，尽力恢复表单、选择和滚动状态；路由切换由新状态接管。
        if not route_changed and not branch_exposed:
            try:
                restore_result = page.evaluate(STATE_RESTORE_JS, snapshot_before)
                wait_settled(page)
            except Exception as restore_error:
                restore_result = {"restored": 0, "skipped": 0, "error": str(restore_error)}
        elif branch_exposed:
            restore_result = {"restored": 0, "skipped": "preserved newly exposed branch for scan"}
        zones = {}
        for k in ("textLen", "textHead", "bodyDigest", "pagination", "tableFirstRowDigest", "formValues", "controls", "controlCount", "tables", "tableCount", "tablesTruncated", "visibleNodeCount", "visibleShape", "overlays", "scroll", "stickies", "locatedRows", "summary"):
            if sig_before.get(k) != sig_after.get(k):
                zones[k] = {"before": str(sig_before.get(k))[:120], "after": str(sig_after.get(k))[:120]}
        check()
        post_state_id = make_state_id("", sig_after.get("url", ""), extra=sig_after)
        discovered_refs = page.evaluate("() => Array.from(document.querySelectorAll('[data-proto-id]')).map(e => e.getAttribute('data-proto-id')).filter(Boolean)")
        # 语义推断（仅机械观察，不谄强靠）：
        #   targetDisabled：tap 时该元素是否已禁用（区分“点了禁用按钮” vs “点了可用按钮”）
        #   actionTaken：tap 后是否实际生效（导航/筛选/打开浮层/填充/无响应）
        target_disabled = bool(info.get("disabled"))
        action_class = ("confirmation_candidate" if info.get("confirmation_candidate") else
                        "submit_candidate" if info.get("form_submit") else classify_action(info, act))
        # actionTaken 由通用观察证据归纳，不再把所有 DOM 差分都笼统标成 unclassified。
        action_taken, semantic_evidence, semantic_domains = classify_observation(
            info, act, route_changed, overlay, panel, toasts, zones)
        outcome = "changed" if action_taken != "none" or zones else "no-change"
        ev = {
            "ts": time.time(), "page": None, "ref": f"p{args.ref}", "action": act,
            "target": info.get("text", ""), "text": args.text or "",
            "url_before": url_before, "url_after": sig_after.get("url", ""),
            "route_changed": route_changed,
            "parent_state": pre_state_id, "state_id": post_state_id,
            "target_disabled": target_disabled, "action_taken": action_taken, "action_class": action_class, "outcome": outcome,
            "semantic_evidence": semantic_evidence, "semantic_domains": semantic_domains,
            "geometry_evidence": geometry_evidence,
            "discovered_refs": discovered_refs[:500],
            "state_snapshot": snapshot_before,
            "restore_result": restore_result, "branch_exposed": branch_exposed,
            "toasts": toasts, "overlay": overlay, "confirmation_overlay": confirmation_overlay,
            "confirmation_result": confirmation_result, "confirmation_result_state_id": post_state_id if confirmation_result else None,
            "panel": panel, "panel_closed": panel_closed,
            "hover_style": hover_style, "revert": reverted,
            "zones_changed": zones, "apis": apis,
        }
        # 页面归属只按 canonical route 精确匹配；不能把 detail 子路由前缀误当成父页身份。
        source_page = find_page_for_url(st.get("pages", []), url_before, exact=True)
        best = source_page.get("name") if source_page else None
        ev["page"] = best
        page_record = next((pg for pg in st.get("pages", []) if pg.get("name") == best), None)
        # 动作前签名是实际分支父节点；页面 current_state 可能是旧 DOM 状态，不能覆盖真实前态。
        parent_state_id = pre_state_id
        ev["parent_state"] = parent_state_id
        page_record_before = find_page_for_url(st.get("pages", []), url_before, exact=True)
        ev["source_scan_state_id"] = (page_record_before or {}).get("current_state_id") or ""
        parent_state = ensure_state(st, parent_state_id, best or "", url_before, status="observed", signature=sig_before)
        if page_record and parent_state_id not in page_record.setdefault("state_ids", []):
            page_record["state_ids"].append(parent_state_id)
        if page_record:
            page_record["current_state_id"] = parent_state_id
        # A tap candidate is not marked covered until the successful event is persisted below.
        known_refs = set(parent_state.get("interactive_refs", []))
        newly_discovered_refs = [r if str(r).startswith("p") else "p" + str(r) for r in discovered_refs if (r if str(r).startswith("p") else "p" + str(r)) not in known_refs]
        post_state = ensure_state(st, post_state_id, best or "", sig_after.get("url", ""),
                                  status="discovered", signature=sig_after,
                                  discovered_refs=newly_discovered_refs[:500],
                                  discovery_source={"parent_state":parent_state_id,
                                                    "source_scan_state_id":ev.get("source_scan_state_id") or "",
                                                    "trigger_ref":ev["ref"]},
                                  overlay=overlay, panel=panel,
                                  confirmation_overlay=confirmation_overlay,
                                  confirmation_result=confirmation_result,
                                  parent_state=parent_state_id)
        if page_record and post_state_id not in page_record.setdefault("state_ids", []):
            page_record["state_ids"].append(post_state_id)
        parent_state["event_count"] = int(parent_state.get("event_count", 0)) + 1
        if post_state_id != pre_state_id:
            if post_state_id not in parent_state.setdefault("children", []):
                parent_state["children"].append(post_state_id)
        else:
            post_state["status"] = "observed"
        if route_changed or overlay or panel or newly_discovered_refs or (confirmation_result and confirmation_result.get("clicked")):
            enqueue_exploration(st, "scan_state", best or "", post_state_id,
                                {"url": sig_after.get("url", ""), "trigger_ref": ev["ref"],
                                 "confirmation_result": bool(confirmation_result and confirmation_result.get("clicked"))},
                                "tap 后出现新 refs/浮层/面板、确认结果态或路由变化，需要重新 scan", 40)
        ev["event_id"] = event_id(ev)
        ev["status"] = "tapped"
        st["events"].append(ev)
        # 重复 tap 折叠：同一 ref 重扫后重新 tap 会产生内容一致的事件（仅 ts / 自动 DOM id 不同），
        # 此处即时折叠，避免状态机与结构册出现冗余行、pages/*.html 出现重复 data-branch 块。
        st["events"], folded = dedup_events(st["events"])
        persisted_event = next((x for x in reversed(st["events"]) if x.get("event_id") == ev["event_id"]), ev)
        if persisted_event.get("status") == "tapped":
            record_tap_task_completion(st, persisted_event)
        if folded:
            print(f"NOTE: Collapsed {folded} duplicate events with matching observations, keeping the latest.")
        save_pstate(args.session, st)
        print(json.dumps({
            "ref": f"p{args.ref}", "action": act, "target": info.get("text", ""),
            "route_changed": route_changed, "action_class": action_class, "toasts": toasts,
            "overlay": overlay, "confirmation_overlay": confirmation_overlay,
            "confirmation_result": confirmation_result, "confirmation_result_state_id": post_state_id if confirmation_result else None,
            "panel": panel, "panel_closed": panel_closed,
            "hover_style": hover_style, "revert": reverted,
            "zones_changed": zones, "apis": apis,
        }, ensure_ascii=False, indent=2))
        if route_changed:
            # 路由候选保持 pending；只有显式 scope 命令可批准 jump_target/included。
            target_url = sig_after.get("url", "")
            target_page = find_page_for_url(st.get("pages", []), target_url, exact=True)
            if target_page:
                best = target_page.get("name")
                if not target_page.get("scope_source"):
                    target_page["scope_source"] = {"page":ev.get("page") or "", "ref":ev["ref"],
                        "evidence":{"target_text":info.get("text", ""),"href":info.get("href", ""),"kind":"observed-route-transition"}}
                target_page["observed_route_evidence"] = {"source_page":ev.get("page") or "", "source_ref":ev["ref"],
                                                           "url_before":url_before, "url_after":target_url,
                                                           "event_id":ev.get("event_id")}
                ev["route_page"] = best
                ev["route_scope_status"] = page_scope_status(target_page)
                note = f"Destination [{best}] has scope_status={ev['route_scope_status']}. Require an explicit scope decision before scan or traverse."
                ev["scope_candidate"] = {"name": best, "route": target_url, "status": ev["route_scope_status"]}
            else:
                title = ""
                try:
                    title = page.title().strip()
                except Exception:
                    pass
                target_page, created = register_scope_candidate(
                    st, target_url, title=title, source_page=ev.get("page") or "", source_ref=ev["ref"],
                    evidence={"target_text":info.get("text", ""),"href":info.get("href", ""),"kind":"observed-route-transition"})
                best = target_page.get("name")
                ev["route_page"] = best
                ev["route_scope_status"] = page_scope_status(target_page)
                note = f"Discovered pending page [{best}]. Explicitly include or exclude it before scanning."
                ev["scope_candidate"] = {"name": best, "route": target_url, "status": "pending"}
            # Keep a pending destination outside the source page's state ledger until scope is approved.
            if target_page and page_scope_status(target_page) in ("included", "jump_target"):
                post_state["page"] = best
                if page_record and post_state_id in page_record.get("state_ids", []):
                    page_record["state_ids"].remove(post_state_id)
                if post_state_id not in target_page.setdefault("state_ids", []):
                    target_page["state_ids"].append(post_state_id)
                target_page["current_state_id"] = post_state_id
                target_page["needs_scan"] = True
                for task in st.get("exploration_queue", []):
                    if task.get("kind") == "scan_state" and task.get("state_id") == post_state_id and task.get("status") == "pending":
                        task["page"] = best
            print("NOTE: Route changed: " + note)
            save_pstate(args.session, st)
        append_step(args.session, "main", "proto_tap", f"tap p{args.ref} [{act}] {info.get('text','')}", sig_after.get("url", url_before))
        ev["ok"] = True
        ev["status"] = "tapped"
        return ev

