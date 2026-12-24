# -*- coding: utf-8 -*-
"""核心操作：dump 提元素 / act 点击输入 / 盒模型检查 / js 执行 / 局部截图"""
import json, os, re, sys, time
from .session import append_step, get_current_goal, get_session_meta_file, load_state, patch_step, save_state
from .capture import dedupe_apis, drain_api_log, drain_cdp_network, drain_network_pages, enable_network_capture, inject_api_hook, mark_api_kind
from .nav import resolve_nav
from .interact import TOAST_JS, WAIT_LOCAL, WAIT_NAV, capture_shot_dedup, capture_shot_file, clear_highlight, drain_ui_messages, drain_until_network_quiet, highlight_element, hook_ui_messages, resolve_element_label, resolve_field_context, save_dump_text, wait_stable
from .browser import get_authorized_pages, require_authorized_page
from .url_util import url_allowed, url_matches_prefix
from .observe import observe_elements, observe_element, occlusion_diagnostic



def _session_prefixes(session_id):
    with open(get_session_meta_file(session_id), encoding="utf-8") as stream:
        return json.load(stream).get("prefixes", [])

# 心跳/长轮询类 URL 特征（接口降噪打标依据；收窄模式避免误伤业务路径）
_NOISE_URL = re.compile(
    r"heartbeat|heart-beat|longpoll|long-poll|comet|/ws\b|websocket|eventstream|sse|stream|keepalive|ping",
    re.I)


def dump_ui(page, session_id, branch, shot=False, purpose="", gid_override=None, cdp_get=None,
            evidence=None, deep=False):
    """提取视口内可交互元素并编号，输出极简结构化文本，单步 Token 消耗 < 200。
    同时：自动探测面包屑更新导航 → dump 文本存档为文本证据（截图看不见的 DOM 信息可审计）。"""
    js_code = r"""
    () => {
        // 先清理上一轮 dump 遗留的编号：否则多次 dump 后编号复用会导致
        // locator('[data-agent-id="N"]') 命中多个元素（strict mode violation），
        // 使 act/highlight/resolve_element_label 直接报错。
        document.querySelectorAll('[data-agent-id]').forEach(el => el.removeAttribute('data-agent-id'));
        const elements = document.querySelectorAll('button, input, select, textarea, a, [role="button"], [role="tab"]');
        let index = 0, result = [], consoleResult = [];
        elements.forEach(el => {
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            if (rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none') {
                el.setAttribute('data-agent-id', index);
                const tag = el.tagName.toLowerCase();
                const type = (el.type || '').toLowerCase();
                const name = (el.name || '').toLowerCase();
                const elId = (el.id || '').toLowerCase();
                const cls = (el.className || '').toLowerCase();
                const placeholder = (el.placeholder || el.getAttribute('placeholder') || '').trim();
                const aria = (el.getAttribute('aria-label') || '').trim();
                let label = '', consoleLabel = '';
                if (tag === 'textarea' || (tag === 'input' && ['text', 'search', '', 'tel', 'email', 'password'].includes(type))) {
                    if (aria && aria.length < 15 && aria.indexOf('\n') === -1) {
                        label = aria;
                    } else if (name.includes('search') || elId.includes('search') || cls.includes('search') || cls.includes('s_ipt') || cls.includes('chat-input') || elId.includes('chat') || name.includes('wd') || name.includes('kw')) {
                        label = '搜索输入栏'; consoleLabel = 'Search field';
                    } else if (type === 'password' || name.includes('pass')) {
                        label = '密码输入栏'; consoleLabel = 'Password field';
                    } else if (tag === 'textarea') {
                        label = '多行输入栏'; consoleLabel = 'Multiline field';
                    } else {
                        label = '文本输入栏'; consoleLabel = 'Text field';
                    }
                } else {
                    label = el.innerText || aria || placeholder || el.value || el.name || '';
                }
                label = label.replace(/\s+/g, ' ').trim().slice(0, 35);
                result.push(`[${index}] <${tag}> "${label}"`);
                consoleResult.push(`[${index}] <${tag}> "${consoleLabel || label}"`);
                index++;
            }
        });
        return {audit: result.join('\n'), console: consoleResult.join('\n')};
    }
    """
    _basis = ""
    try:
        _basis = (load_state(session_id) or {}).get("last_focus_basis", "")
    except Exception:
        pass
    _basis = _basis.replace('显式句柄 ', 'explicit handle ', 1) if _basis.startswith('显式句柄 ') else {'最新tab': 'most recent tab'}.get(_basis, _basis)
    prefixes = _session_prefixes(session_id)
    require_authorized_page(page, prefixes)
    title = page.title().strip()
    safe_url = require_authorized_page(page, prefixes)
    print(f"--- [Active page: {title}] ({safe_url}) [Focus: {_basis or 'default'}] ---")
    labels = page.evaluate(js_code)
    require_authorized_page(page, prefixes)
    ui_text = labels['audit']
    print(labels['console'] or "(No visible interactive elements)")
    if deep:
        print("--- Deep DOM/ARIA observations (diagnostic only) ---")
        print(json.dumps(observe_elements(page), ensure_ascii=False, indent=2))
    # 统一导航解析：优先探测面包屑，探测不到回落人工 nav 设置
    nav = resolve_nav(page, session_id)
    inject_api_hook(page)
    gid = gid_override if gid_override is not None else (get_current_goal(session_id) or {}).get("id")
    detail = f"提取页面交互元素 ({len(ui_text.splitlines()) if ui_text else 0} 个)"
    if shot:
        seq = append_step(session_id, branch, "dump", detail, require_authorized_page(page, prefixes), nav=nav, gid=gid, purpose=purpose)
        # 需求 1.4：操作前若页面与上次截图时无变化（元素清单/正文/URL 指纹相同）→ 跳过截图，
        # 省时省空间；元素清单与接口采集仍照常保留。有变化才截图并更新指纹。
        # 统一走 capture_shot_dedup（与 js/act/check_style/verify 共用同一指纹状态）。
        readiness = {}
        shot_name, _skip_shot, _ev = capture_shot_dedup(
            page, session_id, seq, purpose=purpose, nav=nav,
            evidence=evidence, dedup=True, readiness=readiness)
        dump_name = save_dump_text(session_id, seq, ui_text)
        # 稳定等待窗口吸收懒加载 XHR 后再 drain（接口块与截图/元素清单 patch 回同一条记录）
        apis = drain_cdp_network(page)
        if cdp_get:
            apis = apis + cdp_get()
        if not apis:
            apis = drain_api_log(page, prefixes)
        # 为 dump 步骤捕获的接口补齐时间戳和次生属性（页面渲染/加载期次生接口）
        for _a in apis:
            if not _a.get("ts"):
                _a["ts"] = time.time()
            if "_kind" not in _a:
                _a["_kind"] = "indirect"
        patch_step(session_id, seq, shot_readiness=readiness,
                   **({"shot": shot_name} if shot_name else {}),
                   **({"dump_text": dump_name} if dump_name else {}),
                   **({"apis": apis} if apis else {}),
                   **({"shot_skipped": True} if _skip_shot else {}),
                   **({"evidence": _ev} if _ev else {}))
    else:
        apis = drain_cdp_network(page)
        if cdp_get:
            apis = apis + cdp_get()
        if not apis:
            apis = drain_api_log(page, prefixes)
        for _a in apis:
            if not _a.get("ts"):
                _a["ts"] = time.time()
            if "_kind" not in _a:
                _a["_kind"] = "indirect"
        append_step(session_id, branch, "dump", detail, require_authorized_page(page, prefixes), apis=apis, nav=nav, gid=gid, purpose=purpose)

def fill_document_bodies(shot_page, *api_groups):
    """document/当前 URL 接口响应体缺失时，用整页 HTML 兜底填充（**懒取**）。
    背景：CDP 对页面导航主请求的响应体常取不到（为空），报告弹窗需能看到实际页面内容。
    性能：`page.content()` 开销与页面重量强相关（轻页≈0.01s，重页可达≈0.9s/次），
    因此**仅在确有缺失时才调用**，避免每个动作步骤都白付这笔开销。
    判定：`resource_type == 'document'` 或 `url == 当前页面 URL`（导航主请求 CDP 可能标为 xhr）。
    返回是否实际取过 HTML（供诊断/测试）。
    """
    try:
        cur_url = shot_page.url.rstrip("/")
    except Exception:
        return False

    def _needs(a):
        u = (a.get("url") or "").rstrip("/")
        return (not a.get("response")) and (a.get("resource_type") == "document" or u == cur_url)

    try:
        if not any(_needs(a) for grp in api_groups for a in grp):
            return False
        _t0 = time.time()
        html = shot_page.content() or ""
        if os.environ.get("AGENT_DEBUG"):
            print(f"DBG content: read full page HTML in {time.time()-_t0:.2f}s len={len(html)}", file=sys.stderr)
        for grp in api_groups:
            for a in grp:
                if _needs(a):
                    a["response"] = html
        return True
    except Exception:
        return False

def _find_new_pages(context, source, pre_pages, pre_urls, prefixes, pw, port, window_s):
    """Prefer page identity; retry the local CDP fallback within the same budget."""
    import urllib.request

    start = time.monotonic()
    deadline = start + window_s
    next_cdp = start + min(0.35, window_s / 3)
    while True:
        live = get_authorized_pages(context, prefixes)
        fresh = [pg for pg in live if pg not in pre_pages and not pg.is_closed()]
        if fresh:
            return fresh, None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return [], None
        if pw is not None and port and time.monotonic() >= next_cdp:
            other = None
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=min(0.25, remaining)) as response:
                    targets = json.load(response)
                known = pre_urls | {pg.url.rstrip("/") for pg in live}
                missing = {(t.get("url") or "").rstrip("/") for t in targets if t.get("type") == "page"
                           and any(url_matches_prefix(t.get("url") or "", p) for p in prefixes)} - known
                remaining = deadline - time.monotonic()
                if missing and remaining > 0:
                    other = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}",
                                                        timeout=max(1, int(remaining * 1000)))
                    fresh = [pg for pg in get_authorized_pages(other.contexts[0], prefixes)
                             if pg.url.rstrip("/") in missing and not pg.is_closed()]
                    if fresh:
                        return fresh, other
            except Exception:
                pass
            if other:
                try:
                    other.close()
                except Exception:
                    pass
            next_cdp = time.monotonic() + 0.2
        pause = min(0.1, max(0.0, deadline - time.monotonic()))
        if not pause:
            continue
        # Pump Playwright events without requiring the source page to remain open.
        tick = time.monotonic()
        try:
            if source.is_closed():
                context.wait_for_event("page", timeout=max(1, int(pause * 1000)))
            else:
                source.wait_for_timeout(max(1, int(pause * 1000)))
        except Exception:
            # In a disconnected context the wait can fail immediately; avoid a busy loop.
            time.sleep(max(0.0, pause - (time.monotonic() - tick)))


def do_action(page, session_id, branch, action, element_id, text="", shot=False, purpose="", gid_override=None, pw=None, cdp_get=None, evidence=None, deep=False):
    """后台 CDP 级触发，不抢占物理鼠标与前台焦点。
    操作前：提取元素可读描述（审计看得懂点了什么）+ 滚动到视口中心 + 红色描边高亮；
    操作后：截图（稳定等待+顶部标注条），再清除高亮。"""
    _t_start = time.time()
    # 基线必须在 click 之前采样：点击后新 tab 已存在会导致 fresh 恒空、永远检测不到新页
    try:
        with open(get_session_meta_file(session_id), "r", encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        meta = {}
    _prefixes = meta.get("prefixes", [])
    pre_click_url = require_authorized_page(page, _prefixes)
    source_allowed = lambda: not page.is_closed() and url_allowed(page.url, _prefixes)
    # 操作前提取元素可读描述（click/fill 会改变文本，必须先取）
    console_label = {}
    element_label = resolve_element_label(page, element_id, console=console_label)
    element_desc = f"[{element_id}]「{element_label}」" if element_label else f"[{element_id}]"
    display_label = console_label.get('label', element_label)
    display_desc = f'[{element_id}] "{display_label}"' if display_label else f"[{element_id}]"
    # 高亮：滚动到视口中心 + 红色描边，让截图肉眼可见点了哪里
    highlighted = highlight_element(page, element_id)
    selector = f'[data-agent-id="{element_id}"]'
    locator = page.locator(selector)
    if deep:
        try:
            diagnostic = occlusion_diagnostic(observe_element(page, selector, sample_limit=5))
            if diagnostic["status"] == "occluded":
                print("WARN: Deep geometry diagnostic: target may be occluded; action will proceed without automatic correction.")
                if diagnostic.get("occluder"):
                    print(f"  Occluder hint: {diagnostic['occluder']}")
            elif diagnostic["status"] == "unknown":
                print(f"WARN: Deep geometry diagnostic: {diagnostic['hint']}")
        except Exception as exc:
            print(f"WARN: Deep geometry diagnostic unavailable ({type(exc).__name__}); action will proceed.")
    # 前端响应通道（可选，init --hook-messages 开启）：操作前挂钩 UI 库消息方法，
    # 捕获闪现过快的校验提示（Toast 自动探测）
    _hook_on = bool(meta.get("hook_messages"))
    if _hook_on and action in ("click", "fill"):
        hook_ui_messages(page)
    # context 级网络捕获已在 resolve_target_page 启动（覆盖本命令全窗口），
    # 此处直接复用其 get_events 句柄；同 tab 跳转仍用 page.url 判定。
    _cdp_get = cdp_get
    _cdp_stop = None
    new_pages = []
    context = page.context
    pre_pages = set(context.pages)
    pre_urls = {pg.url.rstrip("/") for pg in get_authorized_pages(context, _prefixes)}
    # Read the trigger on the source document, not after a possible navigation.
    target_element = {"dump_id": element_id, "label": element_label}
    target_handle = None
    if shot:
        try:
            target_handle = locator.element_handle(timeout=500)
        except Exception:
            pass
    try:
        observed = locator.evaluate("""el => ({tag: el.localName, role: el.getAttribute('role'),
            dom_id: el.id || null, test_id: el.getAttribute('data-testid'),
            name: el.getAttribute('name'), opens_new: el.target === '_blank' || el.tagName === 'A'})""", timeout=800)
        _opens_new = observed.pop("opens_new", False)
        target_element.update({k: v for k, v in observed.items() if v})
    except Exception:
        _opens_new = False
    _pre_docs = set(pre_urls)  # 操作前已存在的文档（直接判定信号）
    _t_action_window = time.time()  # 本命令操作窗口起点（影子捕获残留过滤依据）

    # 直接/次生判定（准确语义）：
    #   直接 = 元素直接绑定的操作事件，触发后直接调用的接口（可能有多个）——
    #          即操作（点击/输入）的同步调用栈内发起的请求；
    #   次生 = 元素操作只触发新的 DOM 加载（跳转/弹窗/懒加载），不涉及直接接口调用，
    #          接口由新的 DOM 调用——即操作同步调用栈结束后、由新 DOM 加载触发的请求。
    # 关键时序实现：
    #   【必须在操作前清空旧缓冲】——否则操作同步触发的直接接口，会被操作后的 clear 直接丢弃！
    if _cdp_get:
        _cdp_get()  # 操作前清空缓冲（排除操作前的历史接口）

    _t_click_end = 0.0
    click_error = None
    try:
        require_authorized_page(page, _prefixes)
        if action == "click":
            try:
                locator.click(timeout=3000)
            except Exception as exc:
                if not page.is_closed():
                    require_authorized_page(page, _prefixes)
                    raise
                # A click can dispatch successfully and close its page before Playwright returns.
                # Continue observation only; never re-click, and require a trusted replacement page.
                click_error = exc
            _t_click_end = time.time()
            if click_error is None:
                print(f"SUCCESS: Clicked element {display_desc}")
            detail = f"点击元素 {element_desc}"
        elif action == "fill":
            ctx = resolve_field_context(page, element_id) or {}
            locator.fill(text, timeout=3000)
            actual = (resolve_field_context(page, element_id) or {}).get("value", "") if source_allowed() else ""
            field_hint = ctx.get("field") or ctx.get("ph") or ctx.get("row") or ""
            print(f"SUCCESS: Filled element {display_desc} (field: {field_hint or 'unknown'}; actual value: {actual or '(empty)'})")
            detail = f"在元素 {element_desc} 输入: {text}（字段: {field_hint or '未知'} | 实际值: {actual or '(空)'}）"
            _t_click_end = time.time()
        else:
            detail = f"执行操作 {action} 于元素 {element_desc}"
    finally:
        if highlighted and source_allowed():
            clear_highlight(page, element_id)
    if source_allowed():
        inject_api_hook(page)

    # 需求 2.2：Toast/提示即时取证。两个时间窗：
    #   ① 立即窗（0.2s，原先固定 0.8s）：捕获操作后瞬时弹出的提示；
    #   ② 等待窗：提示探测已合并进接口静默轮询（见下 on_toast=_grab_toast），
    #      可捕获“接口返回后才弹出”的提示（旧实现只测立即窗，会漏掉这类）。
    _toast_text = ""
    _toast_shot = ""
    _toast_done = {"v": False}

    def _grab_toast(texts):
        """首次发现可见提示即即时截图取证（仅一次）。"""
        nonlocal _toast_text, _toast_shot
        if _toast_done["v"] or not texts or not source_allowed():
            return
        _toast_done["v"] = True
        _toast_text = " | ".join(str(x) for x in texts)[:300]
        _tname = f"toast_{time.strftime('%Y%m%d_%H%M%S')}_{os.getpid() % 10000}.png"
        _toast_shot = capture_shot_file(page, session_id, _tname, allowed=source_allowed) or ""
        if os.environ.get("AGENT_DEBUG"):
            print(f"DBG toast: captured [{_toast_text[:60]}] shot={_toast_shot}", file=sys.stderr)

    if action in ("click", "fill"):
        try:
            _t_toast0 = time.time()
            while time.time() - _t_toast0 < 0.2 and source_allowed():
                _tts = page.evaluate(TOAST_JS)
                if _tts:
                    _grab_toast(_tts)
                    break
                page.wait_for_timeout(50)
        except Exception:
            pass

    _phase_a = []      # 静默等待前的早期到达（原“直接窗”）
    _phase_b = []      # 静默等待窗到达（原“次生窗”）——判定改由事件级信号完成
    _net_status = None
    _net_info = None
    if _cdp_get and source_allowed():
        try:
            # Early response dispatch, then retain the original quiet / pending budgets.
            page.wait_for_timeout(300)
            _phase_a = _cdp_get()
            _is_click = (action == "click")
            _phase_b, _net_status, _net_info = drain_until_network_quiet(
                page, _cdp_get,
                max_ms=(1800 if _is_click else 1100),
                quiet_ms=(400 if _is_click else 300),
                long_ms=(1000 if _is_click else 700),
                on_toast=_grab_toast, allowed=source_allowed)
        except Exception:
            if source_allowed():
                raise
    _t1 = time.time()
    if os.environ.get("AGENT_DEBUG"):
        print(f"DBG do_action: early={len(_phase_a)} quiet={len(_phase_b)} "
              f"new_pages={len(new_pages)} net={_net_status} op+net={_t1-_t_start:.2f}s", file=sys.stderr)
    browser2 = None
    if action == "click":
        new_pages, browser2 = _find_new_pages(context, page, pre_pages, pre_urls, _prefixes,
                                              pw, meta.get("port"), 3.0 if _opens_new else 1.2)
        if click_error is not None:
            if not new_pages:
                raise click_error
            print("WARN: The source tab closed during the click. A trusted new tab was found, but the click outcome is unconfirmed.", file=sys.stderr)
        for pg in new_pages:
            enable_network_capture(pg, _prefixes)
    _t2 = time.time()
    shot_page = new_pages[-1] if new_pages else page
    try:
        require_authorized_page(shot_page, _prefixes)
        if action == "click":
            wait_stable(shot_page, 3000 if new_pages else 2000,
                        allowed=lambda: not shot_page.is_closed() and url_allowed(shot_page.url, _prefixes))
        safe_url = require_authorized_page(shot_page, _prefixes)
    except PermissionError:
        if browser2 is not None:
            try:
                browser2.close()
            except Exception:
                pass
        raise
    _t3 = time.time()
    # 记录最近操作目标页 URL 到 state：dump 缺省吸附时优先匹配该 URL（语义=最近操作产生的页面，
    # 不依赖 /json 顺序或路径深度，兼容多 tab 切换时新 tab 位置不定的浏览器差异）
    try:
        _st = load_state(session_id)
        _st["last_target_url"] = safe_url
        save_state(session_id, _st)
    except Exception:
        pass
    # 接口捕获：三路来源合并（context 级两窗 + 页面级旧监听 + JS hook 兜底），去重后单份存储
    # 影子捕获（页面级 _NET_BUF）跨命令残留防护：丢弃 ts 早于本命令操作窗口的条目
    _shadow = []
    for _e in drain_network_pages([page] + new_pages):
        if (_e.get("ts") or 0) >= _t_action_window:
            _shadow.append(_e)
    apis = dedupe_apis(_phase_a + _phase_b + (_cdp_get() if _cdp_get else []), _shadow)
    if not apis and source_allowed():
        apis = drain_api_log(page, _prefixes)
    # 事件级直接/次生判定（capture.mark_api_kind）：document→导航；新文档 frame→次生；
    # 发起时刻贴近操作完成→直接（同步发起），滞后→次生（异步发起）；frame 仅作无 init_ts 时的兜底。
    # apis_direct/indirect 双数组废弃，单份 apis 每条自带 _kind。
    _post_urls = {pg.url.rstrip("/") for pg in get_authorized_pages(page.context, _prefixes)}
    mark_api_kind(apis, pre_urls=_pre_docs, new_urls=(_post_urls - _pre_docs) or None,
                  t_done=_t_click_end)
    # 噪声标记：仅对心跳/长轮询类 URL 打 _noise（报告弱化展示）。
    # 注意：duration 长不等于噪声——慢业务接口（如提交处理 1.2s）是重要证据，
    # 只展示耗时，绝不打噪声标，避免误导（"长连接"徽章语义保留给真实常驻连接）。
    for _a in apis:
        if _NOISE_URL.search(_a.get("url") or ""):
            _a["_noise"] = True
    require_authorized_page(shot_page, _prefixes)
    fill_document_bodies(shot_page, apis)
    if _cdp_stop:
        _cdp_stop()
    require_authorized_page(shot_page, _prefixes)
    nav = resolve_nav(shot_page, session_id)
    safe_url = require_authorized_page(shot_page, _prefixes)
    gid = gid_override if gid_override is not None else (get_current_goal(session_id) or {}).get("id")
    # 需求 1.2：有接口超出阈值仍未响应 → 记录 pending_api（本步截图即该时刻的取证）
    _pending_api = []
    if _net_info and _net_status in ("pending", "timeout"):
        _pending_api = (list(_net_info.get("longconn_urls") or []) +
                        list(_net_info.get("pending_urls") or []))[:10]
    _extra_d = {"url_before": pre_click_url, "url_after": safe_url,
                "navigation": "new_tab" if new_pages else "url_change" if safe_url != pre_click_url else "same_url",
                "target_element": target_element}
    if click_error is not None:
        _extra_d["action_outcome"] = "source_closed_action_unconfirmed"
    if _pending_api:
        _extra_d["pending_api"] = _pending_api
    # 需求 2.2：Toast 文本与即时取证截图
    if _toast_text:
        _extra_d["toast"] = _toast_text
    if _toast_shot:
        _extra_d["toast_shot"] = _toast_shot
    if _hook_on and action in ("click", "fill"):
        _msgs = drain_ui_messages(shot_page)
        require_authorized_page(shot_page, _prefixes)
        if _msgs:
            _extra_d["msgs"] = _msgs
    _extra = _extra_d or None
    safe_url = require_authorized_page(shot_page, _prefixes)
    if shot:
        seq = append_step(session_id, branch, f"act:{action}", detail, safe_url, apis=apis,
                          purpose=purpose, nav=nav, gid=gid, element=element_label or f"[{element_id}]",
                          extra=_extra)
        # 等待分档：发生导航/新 tab 用 NAV（等资源与子 iframe）；纯本地交互用 LOCAL（极短窗，需求 2.1）
        _nav_happened = bool(new_pages) or ((shot_page.url or "") != (pre_click_url or ""))
        # act 为「动作证据」：不去重（每步都要独立截图），但支持证据定位（--evidence）
        readiness = {}
        shot_name, _skip_shot, _ev = capture_shot_dedup(
            shot_page, session_id, seq, purpose=purpose, nav=nav,
            element_handle=target_handle if shot_page is page else None,
            element_id=element_id if target_handle is None and not _nav_happened else None,
            evidence=evidence, dedup=False, readiness=readiness,
            wait_mode=(WAIT_NAV if _nav_happened else WAIT_LOCAL))
        _t4 = time.time()
        if os.environ.get("AGENT_DEBUG"):
            print(f"DBG do_action timing: newtab={_t2-_t1:.2f}s waitstable={_t3-_t2:.2f}s capture={_t4-_t3:.2f}s total={_t4-_t_start:.2f}s", file=sys.stderr)
        patch_step(session_id, seq, shot_readiness=readiness,
                   **({"shot": shot_name} if shot_name else {}),
                   **({"evidence": _ev} if _ev else {}))
    else:
        seq = append_step(session_id, branch, f"act:{action}", detail, safe_url, apis=apis,
                    purpose=purpose, nav=nav, gid=gid, element=element_label or f"[{element_id}]",
                    extra=_extra)
    if _hook_on and action in ("click", "fill") and _msgs:
        print("  Frontend messages: " + " | ".join(_msgs))
    if browser2:
        try:
            browser2.close()   # 仅断开重连句柄，不关闭浏览器进程
        except Exception:
            pass
    return seq


def check_style(page, session_id, branch, shot=False, purpose="", gid_override=None, cdp_get=None,
                evidence=None):
    """纯代码量化检测盒模型异常与坏链，零多模态 Token 消耗"""
    js_code = """
    () => {
        let issues = [];
        // 1. 检测坏链图片
        document.querySelectorAll('img').forEach(img => {
            if (img.complete && img.naturalWidth === 0 && img.src) {
                issues.push(`[WARN] 破损图片加载失败: ${img.src.slice(0, 50)}`);
            }
        });

        // 2. 检测文字意外截断 (未加省略号溢出)
        document.querySelectorAll('p, span, h1, h2, h3').forEach(el => {
            if (el.children.length === 0 && el.innerText.trim().length > 0) {
                if (el.scrollWidth > el.clientWidth + 2) {
                    const style = window.getComputedStyle(el);
                    if (style.overflow === 'hidden' && style.textOverflow !== 'ellipsis') {
                        issues.push(`[WARN] 文本异常截断: "${el.innerText.slice(0, 18)}..."`);
                    }
                }
            }
        });

        // 3. 检测交互控件相互挤压遮挡 (AABB碰撞)
        const inputs = Array.from(document.querySelectorAll('button, input, select'));
        for (let i = 0; i < inputs.length; i++) {
            for (let j = i + 1; j < inputs.length; j++) {
                const r1 = inputs[i].getBoundingClientRect();
                const r2 = inputs[j].getBoundingClientRect();
                if (!(r2.left >= r1.right || r2.right <= r1.left || r2.top >= r1.bottom || r2.bottom <= r1.top)) {
                    if (r1.width > 0 && r2.width > 0 && Math.abs(r1.left - r2.left) > 5) {
                        issues.push(`[WARN] 控件重叠遮挡: <${inputs[i].tagName}> 与 <${inputs[j].tagName}>`);
                    }
                }
            }
        }
        return issues.length === 0 ? "PAGE_STYLE_OK: 页面排版正常，未发现文字截断、元素重叠或坏图。" : issues.join('\\n');
    }
    """
    prefixes = _session_prefixes(session_id)
    require_authorized_page(page, prefixes)
    result = page.evaluate(js_code)
    require_authorized_page(page, prefixes)
    style_messages = {
        "PAGE_STYLE_OK:": "PAGE_STYLE_OK: No text clipping, overlapping controls, or broken images found.",
        "[WARN] 破损图片加载失败: ": "[WARN] Broken image: ",
        "[WARN] 文本异常截断: ": "[WARN] Unexpected text clipping: ",
        "[WARN] 控件重叠遮挡: ": "[WARN] Overlapping controls: ",
    }
    for line in result.splitlines():
        for prefix, english in style_messages.items():
            if line.startswith(prefix):
                detail = line[len(prefix):] if prefix != "PAGE_STYLE_OK:" else ""
                if prefix.startswith("[WARN] 控件"):
                    detail = detail.replace("> 与 <", "> and <", 1)
                print(english + detail)
                break
        else:
            print(line)
    inject_api_hook(page)
    nav = resolve_nav(page, session_id)
    gid = gid_override if gid_override is not None else (get_current_goal(session_id) or {}).get("id")
    shot_name = None
    if shot:
        seq = append_step(session_id, branch, "check_style", result, require_authorized_page(page, prefixes), purpose=purpose, nav=nav, gid=gid)
        # 排版检查为只读命令：仅在已就绪且页面无变化时跳过截图。
        readiness = {}
        shot_name, _skip_shot, _ev = capture_shot_dedup(
            page, session_id, seq, purpose=purpose, nav=nav,
            evidence=evidence, dedup=True, readiness=readiness)
        apis = drain_cdp_network(page)
        if cdp_get:
            apis = apis + cdp_get()
        apis = apis or drain_api_log(page, prefixes)
        patch_step(session_id, seq, shot_readiness=readiness,
                   **({"shot": shot_name} if shot_name else {}),
                   **({"apis": apis} if apis else {}),
                   **({"shot_skipped": True} if _skip_shot else {}),
                   **({"evidence": _ev} if _ev else {}))
    else:
        apis = drain_cdp_network(page)
        if cdp_get:
            apis = apis + cdp_get()
        apis = apis or drain_api_log(page, prefixes)
        append_step(session_id, branch, "check_style", result, require_authorized_page(page, prefixes), apis=apis, purpose=purpose, nav=nav, gid=gid)

def run_js(page, session_id, branch, code, shot=False, purpose="", gid_override=None, cdp_get=None,
           evidence=None, code_kind=None, json_errors=False):
    """在受信白名单页面内执行任意 JS（如 sessionStorage 注入），不触碰非白名单页面"""
    code_strip = (code or "").strip()
    prefixes = _session_prefixes(session_id)
    url_before = require_authorized_page(page, prefixes)
    try:
        if code_kind == "expression":
            result = page.evaluate(code)
        elif code_kind == "body":
            result = page.evaluate("async () => {\n" + code + "\n}")
        elif code_kind == "function":
            result = page.evaluate("(" + code_strip + ")()")
        elif code_strip.startswith("()") or code_strip.startswith("function"):
            result = page.evaluate(f"({code_strip})()")
        elif "return " in code:
            # 包含 return 语句，包装为自执行函数
            result = page.evaluate("(() => {\n" + code + "\n})()")
        else:
            # 纯表达式直接求值
            result = page.evaluate(code)
    except Exception as e:
        require_authorized_page(page, prefixes)
        if json_errors:
            raise RuntimeError(f"js_execution_failed:{type(e).__name__}") from None
        print(f"ERROR: JavaScript execution failed: {type(e).__name__}", file=sys.stderr)
        result = None
    require_authorized_page(page, prefixes)

    if result is None:
        print("(JavaScript completed without a return value)")
        out = "(JS 执行完成，无返回值)"
    elif isinstance(result, str):
        print(result)
        out = result
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        out = json.dumps(result, ensure_ascii=False)
    inject_api_hook(page)
    nav = resolve_nav(page, session_id)
    gid = gid_override if gid_override is not None else (get_current_goal(session_id) or {}).get("id")
    shot_name = None
    safe_url = require_authorized_page(page, prefixes)
    route = {"url_before": url_before, "url_after": safe_url,
             "navigation": "url_change" if safe_url != url_before else "same_url"}
    if shot:
        seq = append_step(session_id, branch, "js", out[:200], safe_url, purpose=purpose, nav=nav, gid=gid, extra=route)
        # JS navigation gets the same screenshot safeguards as an observed click navigation.
        readiness = {}
        shot_name, _skip_shot, _ev = capture_shot_dedup(
            page, session_id, seq, purpose=purpose, nav=nav,
            wait_mode=WAIT_NAV if route["navigation"] == "url_change" else None,
            evidence=evidence, dedup=True, readiness=readiness)
        apis = drain_cdp_network(page)
        if cdp_get:
            apis = apis + cdp_get()
        apis = apis or drain_api_log(page, prefixes)
        patch_step(session_id, seq, shot_readiness=readiness,
                   **({"shot": shot_name} if shot_name else {}),
                   **({"apis": apis} if apis else {}),
                   **({"shot_skipped": True} if _skip_shot else {}),
                   **({"evidence": _ev} if _ev else {}))
    else:
        apis = drain_cdp_network(page)
        if cdp_get:
            apis = apis + cdp_get()
        apis = apis or drain_api_log(page, prefixes)
        seq = append_step(session_id, branch, "js", out[:200], require_authorized_page(page, prefixes), apis=apis, purpose=purpose, nav=nav, gid=gid, extra=route)
    return seq

def crop_element(page, element_id, output_path):
    """局部微切片截图，用于复杂图表等按需审核，Token 开销降 90%"""
    selector = f'[data-agent-id="{element_id}"]'
    locator = page.locator(selector)
    locator.screenshot(path=output_path)
    print(f"SUCCESS: Cropped screenshot saved to {output_path}")

