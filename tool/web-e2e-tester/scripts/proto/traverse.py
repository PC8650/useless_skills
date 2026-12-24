# -*- coding: utf-8 -*-
"""结构初筛器（默认不自动 tap）：scan 已登记页面并输出探索前沿。

默认行为：
- 按轮次对 included/jump_target 页面 scan，整理状态/ref/结构任务；
- 不点击交互 refs，不决定下拉/树/Tab/自定义组件选项；
- 输出 frontier 供 LLM 按信息增益、风险与语义范围主动选择动作。

显式 --auto-tap 才启用机械候选点击；--auto-branch 仅是 auto-tap 下的兜底，不能替代 LLM 判定。
写类确认一律不点（确认框默认取消）。
"""
import json, time
from urllib.parse import urljoin
from dcore.url_util import url_allowed
from session_guard import require_session_page
from dcore.session import get_session_meta_file

P = lambda *a: print(*a, flush=True)
from types import SimpleNamespace

from .state import load_pstate, save_pstate, connect, disconnect, wait_settled
from .js_tap import GRID_MARK_JS, PANEL_PRE_JS, OVERLAY_JS, PANEL_JS
from .tap import tap_core
from .scan import scan_core
from .scope import page_scope_status, find_page_for_url, normalize_route, register_scope_candidate, is_jump_target

SAFE_CANCEL_TEXTS = ("取消", "关闭", "关 闭", "×", "✕", "Cancel", "Close", "Dismiss", "No")
AUTO_TAP_ACTION_CLASSES = ("read_only", "reversible_candidate", "selection_candidate",
                           "navigation_candidate", "confirmation_candidate", "submit_candidate")

CLOSE_OVERLAY_JS = r"""
() => {
    const dl = [...document.querySelectorAll('[role=dialog],[aria-modal=true],dialog,.el-dialog,.el-drawer')]
        .find(d => d.getBoundingClientRect().width > 100 && (d.innerText || '').trim());
    if (!dl) return 'none';
    const b = [...dl.querySelectorAll('button')].filter(x => x.getBoundingClientRect().width > 0)
        .find(x => ['取消','关闭','关 闭'].includes((x.innerText || '').trim()));
    if (b) { b.click(); return 'cancelled'; }
    const x = [...dl.querySelectorAll('button')].find(x => x.getBoundingClientRect().width > 0 && !(x.innerText || '').trim());
    if (x) { x.click(); return 'x-closed'; }
    return 'no-close';
}
"""


def settle_branch_lifecycle(info, no_revert, scan_fn, close_panel_fn, close_overlay_fn, close_floaters_fn):
    """通用分支生命周期：先扫描开放现场，再关闭面板/浮层，最后清理残余浮游层。"""
    info = info or {}
    result = {"scanned": False, "panel_closed": None, "overlay_closed": None, "reason": ""}
    if no_revert:
        result["reason"] = "--no-revert"
        return result
    if info.get("branch_exposed"):
        try:
            result["scanned"] = bool(scan_fn())
        except Exception as exc:
            result["scan_error"] = str(exc)
    try:
        if info.get("panel"):
            result["panel_closed"] = close_panel_fn()
    except Exception as exc:
        result["panel_closed"] = "close-error"
        result["panel_error"] = str(exc)
    try:
        if info.get("overlay") or close_overlay_fn is not None:
            result["overlay_closed"] = close_overlay_fn()
    except Exception as exc:
        result["overlay_closed"] = "close-error"
        result["overlay_error"] = str(exc)
    try:
        close_floaters_fn()
    except Exception as exc:
        result["floater_error"] = str(exc)
    return result


def is_branch_state(state):
    """判断是否为可回访的一次性分支状态（浮层/面板）。"""
    state = state or {}
    return bool(state.get("discovery_source", {}).get("trigger_ref")) and bool(
        state.get("overlay_count") or state.get("overlay") or state.get("panel")
    )


def _normal_ref(ref):
    value = str(ref or "")
    return value if value.startswith("p") else "p" + value


def build_branch_replay_path(st, page_name, target_state_id):
    """Return root-to-target trigger edges only when every edge has ledger evidence."""
    states = st.get("states", {})
    current = states.get(target_state_id) or {}
    if not current or current.get("page") != page_name:
        return None, "target state is missing or belongs to another page"
    reversed_edges = []
    visited = set()
    while True:
        current_id = current.get("state_id") or ""
        if current_id in visited:
            return None, "state lineage contains a cycle"
        visited.add(current_id)
        source = current.get("discovery_source") or {}
        source_scan_id = source.get("source_scan_state_id") or ""
        trigger_ref = _normal_ref(source.get("trigger_ref"))
        if not source_scan_id or source_scan_id == current_id:
            break
        parent = states.get(source_scan_id) or {}
        if parent.get("page") != page_name or parent.get("status") != "scanned":
            return None, f"parent scan state unavailable: {source_scan_id}"
        parent_refs = set(parent.get("interactive_refs") or [])
        if trigger_ref not in parent_refs:
            return None, f"trigger {trigger_ref} was not registered in parent {source_scan_id}"
        event = next((e for e in reversed(st.get("events", []))
                      if e.get("page") == page_name and e.get("status") == "tapped"
                      and e.get("ref") == trigger_ref
                      and e.get("parent_state") == (current.get("parent_state") or "")
                      and e.get("state_id") == current_id
                      and (e.get("source_scan_state_id") or "") == source_scan_id), None)
        if not event:
            return None, f"no persisted tap edge {source_scan_id} --{trigger_ref}--> {current_id}"
        reversed_edges.append({"parent_state_id": source_scan_id, "state_id": current_id,
                               "trigger_ref": trigger_ref, "event_id": event.get("event_id")})
        current = parent
    if current.get("page") != page_name or current.get("status") != "scanned":
        return None, "lineage root is not a scanned state on the target page"
    return list(reversed(reversed_edges)), ""


def replay_branch_path(path, current_state_id, tap_ref, scan_state):
    """Replay validated trigger edges and verify every intermediate state."""
    current = current_state_id
    for edge in path or []:
        if current != edge.get("parent_state_id"):
            return None, {"reason": "current state does not match replay edge parent", "failed_edge": edge,
                          "observed_state_id": current}
        result = tap_ref(_ref_num(edge.get("trigger_ref")))
        if not result or result.get("route_changed"):
            return None, {"reason": "trigger tap failed or left the page", "failed_edge": edge}
        observed = scan_state()
        if not observed:
            return None, {"reason": "intermediate state scan failed", "failed_edge": edge}
        if observed != edge.get("state_id"):
            return None, {"reason": "replayed edge reached a different state", "failed_edge": edge,
                          "observed_state_id": observed}
        current = observed
    return current, None


def is_branch_exit_item(item):
    """通用关闭/取消控件识别：仅用于延迟到分支末尾，不推断业务语义。"""
    return str((item or {}).get("text", "")).strip() in SAFE_CANCEL_TEXTS


def plan_branch_refs(state, trigger_ref=""):
    """规划 branch state 内 refs：普通控件先，关闭/取消与触发器最后。"""
    state = state or {}
    trigger = _normal_ref(trigger_ref)
    covered = set(state.get("covered_refs", []))
    items = {x.get("ref"): x for x in state.get("interactive_items", []) if x.get("ref")}
    refs = []
    exits = []
    for ref in state.get("uncovered_refs", []):
        ref = _normal_ref(ref)
        if ref in covered or ref == trigger:
            continue
        (exits if is_branch_exit_item(items.get(ref)) else refs).append(ref)
    # 触发器最后处理：它可能切换/关闭当前分支，避免阻断其它 refs。
    if trigger and trigger not in covered and trigger in {x.get("ref") for x in state.get("interactive_items", [])}:
        exits.append(trigger)
    return refs + exits


def _ref_num(ref):
    return int(str(ref).lstrip("p"))


def cmd_traverse(args):
    st = load_pstate(args.session)
    p, browser, page, _, _, cdp_stop = connect(args.session, args.tab)
    check = lambda: require_session_page(args.session, page)
    budget = float(getattr(args, "budget_seconds", 0) or 600)
    max_rounds = int(getattr(args, "max_rounds", 6) or 6)
    started = time.time()
    stats = {"tapped": 0, "hidden": 0, "retried": 0, "navigated": 0, "panels_closed": 0,
             "overlays_closed": 0, "dialog_refs": 0, "skipped": 0, "budget_stops": 0}
    hidden_refs = {}
    budget_hit = {"flag": False}

    try:
        page.evaluate(GRID_MARK_JS)
        base_tabs = set()
        try:
            from .state import list_tabs as _lt
        except Exception:
            _lt = None
        tabs_opened_urls = []
        def sweep_tabs():
            try:
                from dcore.browser import list_tabs as _ltabs
                import re as _re
                out = _ltabs(args.session) if _ltabs else None
            except Exception:
                return
            # 由 driver tabs 输出解析成本实现成本过高；此处用 Playwright context 直接对比
            try:
                ctx = page.context
                cur = {pg for pg in ctx.pages}
                for extra in list(cur - base_tabs):
                    if extra != page:
                        tabs_opened_urls.append(extra.url[:120])
                        extra.close()
                        stats["tabs_closed"] = stats.get("tabs_closed", 0) + 1
                        cur.discard(extra)
                if tabs_opened_urls:
                    stats["tabs_opened"] = stats.get("tabs_opened", 0) + len(tabs_opened_urls)
                    P(f"[TAB] 关闭运行期新开 tab: {tabs_opened_urls[-3:]}")
                base_tabs.clear(); base_tabs.update({pg for pg in ctx.pages})
            except Exception:
                pass
        try:
            base_tabs.update({pg for pg in page.context.pages})
        except Exception:
            pass

        CLOSE_NEW_FLOATERS_JS = r"""
() => {
    const pre = window.__protoPrePanels || [];
    const preSet = {}; pre.forEach(s => preSet[s] = 1);
    const vis = e => { const s = getComputedStyle(e), r = e.getBoundingClientRect(); return s.display !== 'none' && s.visibility !== 'hidden' && parseFloat(s.opacity || '1') > 0.05 && r.width >= 40 && r.height >= 24 && r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth; };
    const news = [];
    [...document.querySelectorAll('body *')].forEach(e => {
        if (!vis(e)) return;
        const st = getComputedStyle(e);
        if (st.position !== 'fixed' && st.position !== 'absolute') return;
        if (e.closest && e.closest('[data-proto-grid-region]')) return;
        const r = e.getBoundingClientRect();
        const kids = e.querySelectorAll('button,a,[role=button],input,select,[tabindex]:not([tabindex="-1"])');
        const sig = e.tagName + '|' + Math.round(r.left) + ',' + Math.round(r.top) + ',' + Math.round(r.width) + ',' + Math.round(r.height) + '|' + (e.getAttribute('role') || '') + '|' + kids.length;
        if (preSet[sig]) return;
        if (/el-message|el-notification|ant-message|ant-notification/.test(String(e.className))) return;
        if (kids.length < 1 && !(e.innerText || '').trim()) return;
        news.push({ el: e, area: r.width * r.height, z: parseInt(st.zIndex || '0') || 0 });
    });
    if (!news.length) return 'none';
    news.sort((a, b) => (b.z - a.z) || (b.area - a.area));
    const target = news[0].el;
    const btns = [...target.querySelectorAll('button,[role=button]')].filter(x => x.getBoundingClientRect().width > 0);
    const byText = btns.find(x => ['取消','关闭','关 闭','×','✕','Close'].includes((x.innerText || '').trim()));
    if (byText) { byText.click(); return 'closed-text'; }
    const icon = btns.find(x => !(x.innerText || '').trim() && x.getBoundingClientRect().width <= 48);
    if (icon) { icon.click(); return 'closed-icon'; }
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', keyCode: 27, bubbles: true }));
    document.dispatchEvent(new KeyboardEvent('keyup', { key: 'Escape', keyCode: 27, bubbles: true }));
    return 'escaped';
}
"""

        def close_new_floaters():
            try:
                r = page.evaluate(CLOSE_NEW_FLOATERS_JS)
            except Exception:
                return
            if r in ('closed-text', 'closed-icon', 'escaped'):
                stats["floaters_closed"] = stats.get("floaters_closed", 0) + 1
                time.sleep(0.3)
            page.evaluate(PANEL_PRE_JS)  # 关闭后刷新基线


        def out_of_budget():
            if budget and (time.time() - started) > budget:
                budget_hit["flag"] = True
                return True
            return False

        def scan_now(name):
            pgx = next((x for x in st["pages"] if x.get("name") == name), None)
            if not pgx or page_scope_status(pgx) not in ("included", "jump_target"):
                P(f"[SCOPE-BLOCK] {name} 未由 LLM 登记为 included/jump_target；拒绝 scan")
                return False
            troute = (pgx.get("canonical_url") or "").split("#")[-1]
            if not troute:
                P(f"[CANONICAL-MISSING] {name} 未登记 canonical_url；拒绝以最近 observed_url 猜测页面身份")
                return False
            if not page_key_ok(page.url, troute):
                if not navigate_to_page(name, troute):
                    P(f"[REDIRECT-BLOCKED] {name} 目标 {troute[:44]} 无法到达；拒绝扫描错误页面")
                    return False
            save_pstate(args.session, st)
            scan_core(st, page, SimpleNamespace(session=args.session, page=name, tab=args.tab))
            wait_settled(page, check=check)
            return True

        def tap_one(ref, action=None, text=""):
            targs = SimpleNamespace(session=args.session, tab=args.tab, ref=ref, action=action,
                                    text=text, confirm=True, no_revert=False)
            return tap_core(st, page, targs)

        def tap_with_retry(name, ref):
            info = tap_one(ref)
            if info is None:
                try:
                    pr = page.evaluate("() => ({u: location.hash.slice(0,55), n: document.querySelectorAll('[data-proto-id]').length, h: !!document.querySelector('[data-proto-id=p" + str(ref) + "]'), vis: (function(){var e=document.querySelector('[data-proto-id=p" + str(ref) + "]');if(!e)return 'no';var s=getComputedStyle(e);return (s.display!=='none'&&s.visibility!=='hidden')?'v':'h'})()})")
                    P(f"  [DBG] live={pr['u']} stamps={pr['n']} exists={pr['h']} vis={pr['vis']}")
                except Exception as _e:
                    P(f"  [DBG] probe-err {_e}")
                stats["hidden"] = stats.get("hidden", 0) + 1
                hidden_refs.setdefault(name, set()).add("p" + str(ref))
                return None
            return info

        def close_panel(ref):
            stats["panels_closed"] += 1
            page.evaluate("r => { const e = document.querySelector('[data-proto-id=p' + r + ']'); if (e) e.click(); }", str(ref))
            page.wait_for_timeout(250)
            if page.evaluate(PANEL_JS):
                page.keyboard.press("Escape")
                page.wait_for_timeout(200)
                return "escaped" if not page.evaluate(PANEL_JS) else "close-failed"
            return "toggled-closed"

        def close_overlay_once():
            closed = page.evaluate(CLOSE_OVERLAY_JS)
            if closed in ("cancelled", "x-closed"):
                stats["overlays_closed"] += 1
                time.sleep(0.4)
            return closed

        def record_branch_cleanup(info, ref, result):
            sid = (info or {}).get("state_id")
            event = next((e for e in reversed(st.get("events", []))
                          if e.get("state_id") == sid and e.get("ref") == f"p{ref}"), None)
            if not event:
                return
            event["branch_cleanup"] = result
            if result.get("scanned"):
                event["panel_closed"] = "captured-scanned-" + (result.get("panel_closed") or "closed")
                event["revert"] = "captured-scanned-closed"
            elif result.get("reason") == "--no-revert":
                event["panel_closed"] = "kept(--no-revert)"
                event["revert"] = None

        def settle_branch(info, ref, page_name):
            """分支生命周期：先扫描开放现场登记 refs，再关闭面板/浮层，避免跨页污染。"""
            def scan_branch():
                return scan_now(page_name)

            def close_panel_branch():
                return close_panel(ref)

            def close_overlay_branch():
                if (info or {}).get("overlay") or page.evaluate(OVERLAY_JS):
                    return close_overlay_once()
                return None

            result = settle_branch_lifecycle(
                info, getattr(args, "no_revert", False),
                scan_branch, close_panel_branch, close_overlay_branch, close_new_floaters)
            record_branch_cleanup(info, ref, result)
            return result

        def route_page(url):
            return find_page_for_url(st.get("pages", []), url, exact=True)

        HREF_JS = ("r => { const e = document.querySelector('[data-proto-id=p' + r + ']');"
                   " if (!e) return 'missing';"
                   " const a = e.closest ? e.closest('a[href]') : null;"
                   " return (e.tagName === 'A' ? (e.getAttribute('href')||'') : (a ? (a.getAttribute('href')||'') : '')); }")

        def href_scope_status(ref, source_page, source_text=""):
            try:
                href = page.evaluate(HREF_JS, str(ref))
            except Exception:
                return None
            if not isinstance(href, str) or not href:
                return None
            absolute_href = urljoin(page.url, href)
            route = absolute_href.split("#")[-1].split("?")[0]
            if not (route.startswith("/") or href.startswith("http")):
                return None  # 空锚/JS action：目标需动作后证据判定
            # A href proves a destination exists; it does not authorize adding it to scope.
            target = route_page(absolute_href)
            if target:
                return page_scope_status(target)
            candidate, created = register_scope_candidate(
                st, absolute_href, title="", source_page=source_page, source_ref="p"+str(ref),
                evidence={"target_text":source_text,"href":absolute_href,"kind":"anchor-link"})
            save_pstate(args.session, st)
            if created:
                P(f"  [SCOPE-PENDING] p{ref} {source_text[:28]} → {candidate['name']}；需显式 scope 决策")
            return page_scope_status(candidate)

        def navigate_to_page(name, target_route):
            pg_for_route = next((x for x in st.get("pages", []) if x.get("name") == name), {})
            source = pg_for_route.get("scope_source") or {}
            evidence = source.get("evidence") or {}
            href = evidence.get("href") or ""
            use_href = bool(href.startswith(('http://', 'https://', '#')) and
                            normalize_route(href) == normalize_route(target_route))
            destination = urljoin(check(), href if use_href else '#' + target_route)
            with open(get_session_meta_file(args.session), encoding='utf-8') as stream:
                if not url_allowed(destination, json.load(stream).get('prefixes', [])):
                    return False
            try:
                if use_href:
                    if href.startswith("#"):
                        page.evaluate("h => { location.hash = h; }", href)
                    elif href.startswith("http"):
                        page.evaluate("u => { location.href = u; }", destination)
                    else:
                        page.evaluate("u => { location.hash = u; }", target_route)
                else:
                    # No matching observed source link: use only this LLM-approved canonical route.
                    page.evaluate("u => { location.hash = u; }", target_route)
            except Exception:
                return False
            wait_settled(page, check=check)
            time.sleep(0.6)
            return page_key_ok(check(), target_route)

        def page_key_ok(url, target_route):
            return normalize_route(url) == normalize_route(target_route)

        def _same_route(a, b):
            return normalize_route(a) == normalize_route(b)

        def page_priority(name):
            events = [e for e in st.get("events", []) if e.get("page") == name]
            branch_hits = sum(
                1 for e in events
                if e.get("overlay") or e.get("panel") or e.get("route_changed")
                or e.get("toasts") or e.get("semantic_domains")
            )
            page = next((p for p in st.get("pages", []) if p.get("name") == name), {})
            state_ids = page.get("state_ids", []) if page else []
            pending_refs = sum(
                len((st.get("states", {}).get(sid) or {}).get("uncovered_refs", []))
                for sid in state_ids
            )
            # 先补“零分支/少分支”的页面；未触达越多优先级越高。
            return (branch_hits, -pending_refs, name)

        def traverse_page(name, back_url=None, depth=0, rounds=None):
            pg0 = next((x for x in st["pages"] if x.get("name") == name), None)
            if not pg0 or page_scope_status(pg0) not in ("included", "jump_target"):
                P(f"[SCOPE-BLOCK] {name} 未经 LLM 纳入本轮范围；不遍历")
                return
            if (pg0.get("scope_decision_evidence") or {}).get("kind") != "explicit_scope_decision":
                P(f"[SCOPE-BLOCK] {name} 缺少显式 scope 决策证据；不遍历")
                return
            target_route = (pg0.get("canonical_url") or "").split("#")[-1]
            if not target_route:
                P(f"[CANONICAL-MISSING] {name} 缺 canonical_url；不从 observed_url 推断")
                return
            if target_route:
                live_route = page.url.split("#")[-1]
                if live_route.rstrip("/") != target_route.rstrip("/"):
                    if not navigate_to_page(name, target_route):
                        P(f"[NAV-FAIL] {name} 无法到达 {target_route[:50]}；跳过本页")
                        return

            if pg0 and target_route:
                bad_ids = [sid for sid in pg0.get("state_ids", [])
                           if normalize_route((st.get("states", {}).get(sid, {}) or {}).get("url", "")) != normalize_route(target_route)]
                if bad_ids:
                    for sid in bad_ids:
                        st["states"].pop(sid, None)
                    pg0["state_ids"] = [sid for sid in pg0.get("state_ids", []) if sid not in bad_ids]
                    if pg0.get("current_state_id") in bad_ids:
                        pg0["current_state_id"] = None
                    save_pstate(args.session, st)
                    P(f"[PURGE] {name} 清除非本页状态 {len(bad_ids)} 个")
            for _round in range(1 if rounds is None else max(1, rounds)):
                if out_of_budget():
                    break
                if scan_now(name) is False:
                    P(f"[ABORT-PAGE] {name} 无法到达登记路由；跳过本页")
                    return
                pg = next((x for x in st["pages"] if x.get("name") == name), None)
                state = st["states"].get(pg.get("current_state_id") or "", {})
                covered = set(state.get("covered_refs", []))
                pending = [r for r in state.get("uncovered_refs", []) if r not in covered]
                item_by_ref = {x.get("ref"): x for x in state.get("interactive_items", []) if x.get("ref")}
                if not pending:
                    break
                _tapped_at_round_start = stats["tapped"]
                P(f"[TRAVERSE] {name} round={_round + 1} pending={len(pending)}")
                navigated_away_to_back = False
                for ref in pending:
                    if out_of_budget():
                        break
                    rn = _ref_num(ref)
                    item = item_by_ref.get(ref, {})
                    item_text = item.get("text", "")
                    action_class = item.get("action_class", "unknown-effect")
                    if getattr(args, "auto_tap", False) and action_class not in AUTO_TAP_ACTION_CLASSES:
                        stats["skipped"] += 1
                        P(f"  [AUTO-TAP-SKIP] {ref} action_class={action_class}；保留 frontier 待 LLM 判断")
                        continue
                    href_status = href_scope_status(rn, name, item_text)
                    if href_status in ("excluded", "pending"):
                        key = "out_of_scope_pre" if href_status == "excluded" else "scope_pending_pre"
                        stats[key] = stats.get(key, 0) + 1
                        continue
                    ref_source_url = page.url
                    info = tap_with_retry(name, rn)
                    if info is None:
                        continue
                    stats["tapped"] += 1
                    if stats["tapped"] % 8 == 0:
                        sweep_tabs()
                    P(f"  [TAP] {ref} {info.get(chr(97)+chr(99)+chr(116)+chr(105)+chr(111)+chr(110)+chr(95)+chr(116)+chr(97)+chr(107)+chr(101)+chr(110),chr(63))}")
                    if not info.get("route_changed") and info.get("branch_exposed") and not getattr(args, "no_revert", False):
                        settle_branch(info, rn, name)
                    if info.get("route_changed"):
                        url = page.url
                        stats["navigated"] += 1
                        dest = route_page(url)
                        if dest is None:
                            dest, created = register_scope_candidate(
                                st, url, title="", source_page=name, source_ref=str(ref),
                                evidence={"target_text":item_text,"href":"","kind":"observed-route-transition"})
                        dest_status = page_scope_status(dest)
                        if back_url and _same_route(url, back_url):
                            # 返回来源状态前，也必须扫描当前现场并关闭残留浮层/面板。
                            settle_branch(info, rn, dest.get("name"))
                            navigated_away_to_back = True
                            break
                        if dest_status in ("included", "jump_target"):
                            P(f"  [NAV-{dest_status.upper()}] {ref} -> {dest.get('name')} ({url.split('#')[-1][:50]})")
                            source_url = ref_source_url
                            # 先扫描目标页开放现场，再关闭跨页残留面板/浮层。
                            settle_branch(info, rn, dest.get("name"))
                            if depth < 1 and dest.get("name") != name:
                                traverse_page(dest["name"], back_url=source_url, depth=depth + 1)
                            navigate_to_page(name, (pg0.get("canonical_url") or source_url).split("#")[-1])
                            continue
                        if dest_status == "excluded":
                            stats["out_of_scope"] = stats.get("out_of_scope", 0) + 1
                            P(f"  [OUT-OF-SCOPE] {ref} -> {dest.get('name')}；按 LLM scope 决定跳过")
                        else:
                            stats["scope_pending"] = stats.get("scope_pending", 0) + 1
                            P(f"  [SCOPE-PENDING] {ref} -> {dest.get('name')}；保持 pending，需显式 scope 决策后再探索")
                        settle_branch(info, rn, dest.get("name"))
                        source_url = ref_source_url.split("#")[-1]
                        page.evaluate("u => { location.hash = u; }", source_url)
                        wait_settled(page, check=check)
                        time.sleep(0.6)
                        continue
                if navigated_away_to_back or out_of_budget():
                    break
                if stats.get("hidden", 0) and stats["tapped"] == _tapped_at_round_start:
                    P(f"[CONVERGE] {name} 本轮无可见可点候选（hidden={stats['hidden']}），收敛")
                    break
            if name in hidden_refs:
                pgx = next((x for x in st["pages"] if x.get("name") == name), None)
                if pgx:
                    pgx["hidden_refs_at_traverse"] = sorted(hidden_refs[name])
            # 收尾：把当前停留状态入账
            save_pstate(args.session, st)
            # 状态前沿回访：逐个重开浮层/面板并覆盖内部 refs。
            if getattr(args, "auto_branch", False):
                process_branch_states(name)

        def branch_surface_open():
            try:
                return bool(page.evaluate(OVERLAY_JS) or page.evaluate(PANEL_JS))
            except Exception:
                return False

        def close_branch_surface(trigger_ref=""):
            try:
                if page.evaluate(OVERLAY_JS):
                    close_overlay_once()
                elif page.evaluate(PANEL_JS):
                    close_panel(_ref_num(trigger_ref))
            except Exception:
                pass
            try:
                page.evaluate(PANEL_PRE_JS)
            except Exception:
                pass

        def reopen_branch(page_name, state_id, trigger_ref):
            target = st.get("states", {}).get(state_id) or {}
            if not target:
                return None
            replay_path, path_error = build_branch_replay_path(st, page_name, state_id)
            if replay_path is None:
                target["revisit_error"] = {"reason": path_error, "at": time.time()}
                save_pstate(args.session, st)
                P(f"  [BRANCH-UNREACHABLE] {state_id}: {path_error}")
                return None
            page_rec = next((x for x in st.get("pages", []) if x.get("name") == page_name), {})
            troute = (page_rec.get("canonical_url") or "").split("#")[-1]
            if not troute or not navigate_to_page(page_name, troute):
                return None
            close_branch_surface(trigger_ref)
            if not scan_now(page_name):
                return None
            if not replay_path:
                current = page_rec.get("current_state_id")
                if current != state_id:
                    target["revisit_error"] = {"reason": "target branch has no replay lineage and canonical scan did not restore it",
                                                "observed_state_id": current, "at": time.time()}
                    save_pstate(args.session, st)
                    return None
                return current
            root_id = replay_path[0]["parent_state_id"]
            if page_rec.get("current_state_id") != root_id:
                target["revisit_error"] = {"reason": "canonical page did not restore the recorded replay root",
                                            "expected_root_state_id": root_id,
                                            "observed_state_id": page_rec.get("current_state_id"),
                                            "at": time.time()}
                save_pstate(args.session, st)
                return None

            def scan_replay_state():
                if not scan_now(page_name):
                    return None
                return page_rec.get("current_state_id")

            current, replay_error = replay_branch_path(
                replay_path, page_rec.get("current_state_id"),
                lambda ref: tap_one(ref), scan_replay_state)
            if replay_error:
                target["revisit_error"] = {**replay_error, "at": time.time()}
                save_pstate(args.session, st)
                return None
            if current != state_id:
                target["revisit_error"] = {"reason": "replay ended at a different state",
                                            "observed_state_id": current, "at": time.time()}
                save_pstate(args.session, st)
                return None
            return current

        def process_branch_state(page_name, state_id):
            state = st.get("states", {}).get(state_id) or {}
            source = state.get("discovery_source") or {}
            trigger_ref = source.get("trigger_ref") or ""
            if not trigger_ref:
                return False
            revisit = state.setdefault("branch_revisit", {"attempts": 0, "processed_refs": []})
            revisit["attempts"] = int(revisit.get("attempts", 0)) + 1
            opened = reopen_branch(page_name, state_id, trigger_ref)
            if not opened:
                save_pstate(args.session, st)
                return False
            stats["branch_states_visited"] = stats.get("branch_states_visited", 0) + 1
            P(f"  [BRANCH] {page_name} state={state_id} trigger={trigger_ref}")
            guard = 0
            while not out_of_budget() and guard < 100:
                guard += 1
                state = st.get("states", {}).get(state_id) or {}
                refs = plan_branch_refs(state, trigger_ref)
                if not refs:
                    break
                if not branch_surface_open():
                    opened = reopen_branch(page_name, state_id, trigger_ref)
                    if not opened:
                        break
                ref = refs[0]
                rn = _ref_num(ref)
                info = tap_one(rn)
                processed = state.setdefault("branch_revisit", {}).setdefault("processed_refs", [])
                if ref not in processed:
                    processed.append(ref)
                if info is None:
                    close_branch_surface(trigger_ref)
                    continue
                if info.get("route_changed"):
                    page_rec = next((x for x in st.get("pages", []) if x.get("name") == page_name), {})
                    navigate_to_page(page_name, (page_rec.get("canonical_url") or "").split("#")[-1])
                    close_branch_surface(trigger_ref)
                    continue
                if info.get("branch_exposed"):
                    settle_branch(info, rn, page_name)
                if not branch_surface_open():
                    close_branch_surface(trigger_ref)
            close_branch_surface(trigger_ref)
            save_pstate(args.session, st)
            return True

        def process_branch_states(page_name):
            pg = next((x for x in st.get("pages", []) if x.get("name") == page_name), None)
            if not pg or page_scope_status(pg) not in ("included", "jump_target"):
                return
            visited = set()
            while not out_of_budget():
                candidates = []
                for sid in pg.get("state_ids", []):
                    if sid in visited:
                        continue
                    state = st.get("states", {}).get(sid) or {}
                    if not is_branch_state(state):
                        continue
                    trigger_ref = (state.get("discovery_source") or {}).get("trigger_ref") or ""
                    if plan_branch_refs(state, trigger_ref):
                        candidates.append((len(state.get("uncovered_refs", [])), sid))
                if not candidates:
                    break
                _, sid = max(candidates, key=lambda x: (x[0], x[1]))
                visited.add(sid)
                process_branch_state(page_name, sid)
                pg = next((x for x in st.get("pages", []) if x.get("name") == page_name), {})
        requested = list(getattr(args, "pages", None) or [])
        if requested:
            pages = [x for x in requested if page_scope_status(next((p for p in st.get("pages", []) if p.get("name")==x), {})) in ("included", "jump_target")]
            for x in requested:
                if x not in pages:
                    P(f"[SCOPE-BLOCK] requested page {x} is not included/jump_target")
        else:
            pages = [x.get("name") for x in st.get("pages", []) if x.get("name") and page_scope_status(x) in ("included", "jump_target")]
        if not getattr(args, "auto_tap", False):
            P(f"[TRAVERSE-SCAN-ONLY] pages={pages} budget={budget}s; no refs will be tapped")
            for name in pages:
                if out_of_budget():
                    break
                scan_now(name)
            save_pstate(args.session, st)
            from .frontier import build_frontier
            P("[FRONTIER]")
            P(json.dumps(build_frontier(st), ensure_ascii=False, indent=2))
            return
        P(f"[TRAVERSE-AUTO-TAP] pages={pages} budget={budget}s max_rounds={max_rounds}")
        for pass_no in range(max_rounds):
            if out_of_budget():
                break
            ordered = sorted(pages, key=page_priority)
            P(f"[PASS] {pass_no + 1}/{max_rounds} order={ordered}")
            before_activity = stats["tapped"] + stats["navigated"] + stats["hidden"]
            for name in ordered:
                if out_of_budget():
                    break
                traverse_page(name, depth=0, rounds=1)
            after_activity = stats["tapped"] + stats["navigated"] + stats["hidden"]
            if after_activity == before_activity:
                P("[CONVERGE] 本轮所有页面均无可继续触达候选；停止")
                break
        save_pstate(args.session, st)
        P("[STATS] " + json.dumps(stats, ensure_ascii=False))
    finally:
        disconnect(p, browser, cdp_stop)
