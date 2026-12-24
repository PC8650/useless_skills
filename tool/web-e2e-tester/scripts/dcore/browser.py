# -*- coding: utf-8 -*-
"""会话生命周期前端段：启动浏览器/白名单/焦点页解析/Tab 句柄"""
import json, os, socket, subprocess, time, uuid
from .consts import SESSION_BASE_DIR
from .session import append_step, find_free_port, get_session_meta_file, load_state, save_state
from .capture import enable_context_capture, enable_network_capture
from .url_util import resolve_prefixes, url_allowed, url_matches_prefix


def generate_random_session_id():
    """生成隔离防重的会话 ID，如: sess_171923_a9b1"""
    return f"sess_{int(time.time())}_{uuid.uuid4().hex[:4]}"

def resolve_browser_executable(browser_path_arg):
    """解析浏览器启动路径，兼容内置关键词与第三方/PE便携版路径。
    跨平台：Windows / macOS / Linux 的 Edge 与 Chrome 默认安装路径均内置。"""
    builtins = {
        "edge": [
            # Windows
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
            # macOS
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            # Linux
            "/usr/bin/microsoft-edge",
            "/usr/bin/microsoft-edge-stable",
            "/opt/microsoft/msedge/microsoft-edge",
            "/snap/bin/microsoft-edge",
        ],
        "chrome": [
            # Windows
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
            # macOS
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            # Linux
            "/usr/bin/google-chrome",
            "/usr/bin/google-chrome-stable",
            "/opt/google/chrome/chrome",
            "/snap/bin/chromium",
        ]
    }
    arg_lower = browser_path_arg.lower()
    if arg_lower in builtins:
        for candidate in builtins[arg_lower]:
            if os.path.isfile(candidate):
                return candidate
        raise FileNotFoundError(f"Could not find {browser_path_arg} in the default locations. Specify its absolute path.")

    # Explicit executable; automation still requires a browser compatible with Playwright CDP.
    expanded = os.path.expandvars(os.path.expanduser(browser_path_arg))
    if os.path.isabs(expanded) and os.path.isfile(expanded) and (
            expanded.lower().endswith('.exe') if os.name == 'nt' else os.access(expanded, os.X_OK)):
        return expanded

    raise FileNotFoundError(f"Browser executable is missing or invalid: {browser_path_arg}")

def init_session(session_id, prefixes, browser_path_arg, start_url=None, hook_messages=False):
    valid_prefixes = resolve_prefixes(prefixes)
    if not valid_prefixes:
        raise ValueError("Provide at least one trusted URL prefix through --prefixes")
    initial_page = start_url if start_url else valid_prefixes[0]
    if not url_allowed(initial_page, valid_prefixes):
        raise PermissionError("The start URL is outside the trusted scope. Browser startup blocked.")

    browser_exe = resolve_browser_executable(browser_path_arg)
    port = find_free_port()
    profile_dir = os.path.join(SESSION_BASE_DIR, f"profile_{session_id}")
    os.makedirs(profile_dir, exist_ok=True)

    # 前台正常启动，非无头模式，尺寸适中，便于测试人员实时巡检观察
    # 启动空白页 about:blank，避免浏览器加载起始页的空窗期（此时接口无法捕获）；
    # 起始页由 Playwright 导航进入，确保 context 级捕获从导航开始就生效
    cmd = [
        browser_exe,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--window-size=1366,850",
        # 后台运行关键：禁止 Chromium 对最小化/遮挡窗口暂停渲染，
        # 否则后台标签页截图会因渲染节流而挂起
        "--disable-backgrounding-occluded-windows",
        "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding",
        "about:blank"
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    meta = {
        "session_id": session_id,
        "pid": proc.pid,
        "port": port,
        "prefixes": valid_prefixes,
        "browser_exe": browser_exe,
        "profile_dir": profile_dir,
        "hook_messages": bool(hook_messages)
    }
    with open(get_session_meta_file(session_id), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    # 轮询探测 CDP 端口是否就绪，最多等待 5 秒
    ready = False
    for _ in range(25):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(0.2)
                if s.connect_ex(('127.0.0.1', port)) == 0:
                    ready = True
                    break
        except Exception:
            pass
        time.sleep(0.2)

    if not ready:
        print(f"WARN: Debugging port {port} is not ready yet. The browser may still be starting.")

    # context 级网络捕获（Playwright 官方 API）：启动空白页后，用 Playwright 导航到起始页，
    # 从导航开始就捕获起始页加载期接口（如 sugrec），避免浏览器启动空窗期接口丢失
    init_apis = []
    _p = _b = _stop = None
    final_url = initial_page
    try:
        from playwright.sync_api import sync_playwright
        _p = sync_playwright().start()
        _b = _p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=5000)
        _ctx = _b.contexts[0]
        _stop, _get = enable_context_capture(_ctx, valid_prefixes)
        _pg = _ctx.pages[0] if _ctx.pages else _ctx.new_page()
        _pg.goto(initial_page, timeout=20000)
        require_authorized_page(_pg, valid_prefixes)
        _deadline = time.monotonic() + 8.0
        _quiet = 0
        while time.monotonic() < _deadline:
            require_authorized_page(_pg, valid_prefixes)
            _evs = _get()
            if _evs:
                init_apis += _evs
                _quiet = 0
            else:
                _quiet += 1
                if _quiet >= 3:
                    break
            _pg.wait_for_timeout(500)
        final_url = require_authorized_page(_pg, valid_prefixes)
    except Exception as exc:
        # Playwright navigation errors can contain redirect destinations. Do not surface them.
        raise RuntimeError(f"Session [{session_id}] could not finish trusted startup ({type(exc).__name__}). "
                           "Startup evidence was discarded; review scope and close the session before retrying.") from None
    finally:
        disconnect_session(_p, _b, _stop)

    print("SUCCESS: Test session initialized.")
    print(f"- [SESSION_ID]: {session_id}")
    print(f"- Debugging port: {port} (browser PID: {proc.pid})")
    print(f"- Browser: {browser_exe}")
    print(f"- Effective trusted URL prefixes: {valid_prefixes}")
    if hook_messages:
        print("- Frontend message capture: enabled")
    if init_apis:
        print(f"- Initial page requests: {len(init_apis)}")

    # 记录 init 步骤作为主流程根节点（含首页加载期接口）
    append_step(session_id, "main", "init", f"初始化会话，打开 {initial_page}", final_url, apis=init_apis)


def disconnect_session(playwright, browser, stop_capture=None):
    """Release every Playwright CDP wrapper owned by this session, even after errors."""
    extra = list(getattr(playwright, "_web_e2e_extra_browsers", []) or []) if playwright is not None else []
    close_steps = [stop_capture]
    close_steps.extend(item.close for item in extra if item is not None and item is not browser)
    close_steps.append(browser.close if browser is not None else None)
    close_steps.append(playwright.stop if playwright is not None else None)
    for close in close_steps:
        if close is not None:
            try:
                close()
            except Exception:
                pass

def add_prefix(session_id, new_prefixes):
    """动态将目标域名加入会话白名单（更新 meta 的 prefixes）。
    【授权模型】交互式 stdin 确认已取消（LLM 无法在工具调用中应答 input），
    改为：LLM 必须先在对话中向用户问询并获口头授权，然后才能调用本命令。
    本命令自身不再阻塞等待输入，授权责任前移到 LLM 问询环节（SKILL.md 硬约束）。
    基于 session meta 区分，不影响其他任务的并发操作。"""
    meta_file = get_session_meta_file(session_id)
    if not os.path.exists(meta_file):
        raise RuntimeError(f"Session [{session_id}] does not exist. Run init first.")
    with open(meta_file, "r", encoding="utf-8") as f:
        meta = json.load(f)
    old_prefixes = meta.get("prefixes", [])
    merged = resolve_prefixes(old_prefixes + list(new_prefixes))

    meta["prefixes"] = merged
    with open(meta_file, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print(f"SUCCESS: Extended the trusted scope of session [{session_id}].")
    print(f"  Previous prefixes: {old_prefixes}")
    print(f"  New prefixes: {merged}")
    print("  The caller must obtain explicit user authorization before running this command.")
    print("  Extending the scope without authorization violates session isolation.")
    return merged

def get_authorized_pages(context, prefixes):
    """
    【隐私物理隔离层】：
    只在本地内存中比对前缀，非白名单内的任何标签页在此处被静默抛弃，绝不输出到外部控制台。
    """
    authorized = []
    for page in context.pages:
        if not page.is_closed() and url_allowed(page.url, prefixes):
            authorized.append(page)
    return authorized


def require_authorized_page(page, prefixes):
    """Return a trusted URL snapshot; never echo a rejected destination."""
    if not page.is_closed():
        url = page.url
        if url_allowed(url, prefixes):
            return url
    raise PermissionError("The page is closed or outside the session's trusted scope.")

def check_page_whitelist(session_id, page, prefixes):
    """操作后检测：当前页面是否在白名单内。
    若不在，明确报错并提示 add-prefix，禁止静默访问非白名单页面。
    基于 session meta 区分，不影响其他任务的并发操作。"""
    try:
        require_authorized_page(page, prefixes)
        return True
    except PermissionError:
        pass
    # 非白名单页面：明确报错，不泄露页面内容
    print(f"ERROR: The current page is outside the trusted scope of session [{session_id}]. Access blocked.")
    print("  If this page is a test target, obtain explicit user authorization first.")
    print("  Then use add-prefix to add the trusted host.")
    print(f'  Command: python scripts/driver.py add-prefix --session {session_id} --prefixes "<trusted-host>"')
    return False

def resolve_target_page(session_id, tab_handle=None):
    from playwright.sync_api import sync_playwright

    meta_file = get_session_meta_file(session_id)
    if not os.path.exists(meta_file):
        raise RuntimeError(f"Session [{session_id}] is missing or closed. Run init first.")

    with open(meta_file, "r", encoding="utf-8") as f:
        meta = json.load(f)

    p = sync_playwright().start()
    browser = None
    try:
        browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{meta['port']}", timeout=5000)
        context = browser.contexts[0]
        valid_pages = get_authorized_pages(context, meta["prefixes"])
    except Exception:
        disconnect_session(p, browser)
        raise

    # 隐私防范：报错严禁泄露非白名单页面信息
    if not valid_pages:
        browser.close()
        p.stop()
        raise RuntimeError("No active tabs match the trusted prefixes. Other tabs were ignored.")

    # 依据程序分发的安全虚拟句柄选择 (tab_0, tab_1)
    if tab_handle:
        try:
            idx = int(tab_handle.replace("tab_", ""))
            target = valid_pages[idx]
            _focus_basis = f"显式句柄 tab_{idx}"
        except Exception:
            browser.close()
            p.stop()
            raise ValueError(f"Invalid tab handle [{tab_handle}]. Valid range: tab_0 through tab_{len(valid_pages)-1}")
    else:
        # 缺省吸附最近操作产生的页面：优先匹配 state 里记录的 last_target_url（act 操作后写入）；
        # 若匹配失败或等于初始页，则用 CDP /json 枚举所有受信 target，取最后一个（最新创建的 tab）。
        # 不依赖 /json 顺序或路径深度，兼容多 tab 切换时新 tab 位置不定的浏览器差异。
        target = valid_pages[-1]
        _focus_basis = "最新tab"
        try:
            import urllib.request as _ur
            with _ur.urlopen(f"http://127.0.0.1:{meta['port']}/json", timeout=1) as r:
                targets = json.loads(r.read().decode("utf-8"))
            auth_targets = [t for t in targets if t.get("type") == "page"
                            and any(url_matches_prefix(t.get("url") or "", p) for p in meta["prefixes"])]
            _st = load_state(session_id)
            _last = (_st.get("last_target_url") or "").rstrip("/")
            _start = (meta.get("prefixes") or [""])[0].rstrip("/")
            # 候选 URL：优先 last_target_url（非初始页），否则取 CDP /json 最后一个受信 target
            _cand = None
            if _last and _last != _start:
                _cand = _last
            elif auth_targets:
                _cand = (auth_targets[-1].get("url") or "").rstrip("/")
            if _cand and _last and _last != _start:
                _focus_basis = "last_target_url"
            if _cand:
                found = None
                for pg in valid_pages:
                    if pg.url.rstrip("/") == _cand:
                        found = pg
                        break
                if found:
                    target = found
                else:
                    # 候选页不在 context.pages（新开 tab）：重连拿到其 page 对象
                    b2 = p.chromium.connect_over_cdp(f"http://127.0.0.1:{meta['port']}")
                    extra = getattr(p, "_web_e2e_extra_browsers", None)
                    if extra is None:
                        extra = []
                        p._web_e2e_extra_browsers = extra
                    extra.append(b2)
                    for pg in get_authorized_pages(b2.contexts[0], meta["prefixes"]):
                        if pg.url.rstrip("/") == _cand:
                            target = pg
                            valid_pages.append(pg)
                            break
                    else:
                        b2.close()
                        extra.remove(b2)
        except Exception:
            pass

    try:
        require_authorized_page(target, meta["prefixes"])
    except PermissionError:
        disconnect_session(p, browser)
        raise

    # 对所有受信页挂载网络捕获（幂等）：本命令存活窗口内的 XHR 均可捕获，
    # act 点击后旧页/新 tab 的接口都能拿到
    for pg in valid_pages:
        enable_network_capture(pg, meta["prefixes"])

    # context 级网络捕获（Playwright 官方 API）：自动覆盖 context 内所有 page（含新开 tab），
    # 请求头/响应头/响应体完整，比土法 CDP websocket 靠谱。dump/verify/js/api/act 全命令覆盖。
    _cdp_stop, _cdp_get = enable_context_capture(context, meta["prefixes"])

    # 焦点解析依据落盘：dump 首行回显，避免多 tab 时"操作落在哪一页"不可审计
    try:
        _st = load_state(session_id)
        _st["last_focus_basis"] = _focus_basis
        save_state(session_id, _st)
    except Exception:
        pass

    return p, browser, target, valid_pages, _cdp_get, _cdp_stop

def list_tabs(session_id, switch=None):
    """程序向外安全分发虚拟句柄，绝不遍历或泄露外部个人网页。
    switch: 传入 tab_N 时将该受信页设为后续命令的默认焦点（写 last_target_url）。"""
    from playwright.sync_api import sync_playwright

    meta_file = get_session_meta_file(session_id)
    if not os.path.exists(meta_file):
        print(f"ERROR: Session [{session_id}] does not exist.")
        return

    with open(meta_file, "r", encoding="utf-8") as f:
        meta = json.load(f)

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{meta['port']}")
        valid_pages = get_authorized_pages(browser.contexts[0], meta["prefixes"])

        if not valid_pages:
            print("No active trusted tabs.")
            return

        # --switch：把指定受信页设为后续命令的默认焦点（等价显式 --tab，但免每条带参）
        if switch:
            try:
                sidx = int(str(switch).replace("tab_", ""))
            except Exception:
                print(f"ERROR: Invalid --switch handle [{switch}]; expected tab_N")
                browser.close(); p.stop()
                return
            if sidx < 0 or sidx >= len(valid_pages):
                print(f"ERROR: --switch handle [{switch}] is out of range: tab_0 through tab_{len(valid_pages)-1}")
                browser.close(); p.stop()
                return
            _st = load_state(session_id)
            _st["last_target_url"] = valid_pages[sidx].url
            save_state(session_id, _st)
            print(f"SUCCESS: Default tab switched to tab_{sidx}")

        # 焦点标记：与 resolve_target_page 解析依据一致（last_target_url 优先）
        _st2 = load_state(session_id)
        _last_u = (_st2.get("last_target_url") or "").rstrip("/")
        _start_u = (meta.get("prefixes") or [""])[0].rstrip("/")
        print(f"--- Trusted test tabs ({len(valid_pages)}) ---")
        for idx, pg in enumerate(valid_pages):
            marks = []
            if _last_u and pg.url.rstrip("/") == _last_u and _last_u != _start_u:
                marks.append("default focus")
            if idx == len(valid_pages) - 1:
                marks.append("most recent")
            tag = (" [" + "/".join(marks) + "]") if marks else ""
            title = pg.title().replace(chr(10), " ").strip()
            print(f'[Handle: tab_{idx}] Title: "{title}" | URL: {pg.url}{tag}')

