# -*- coding: utf-8 -*-
"""网络层接口捕获（Playwright 事件级，含响应体；白名单页逐页挂载）"""
import json, os, sys, time
from .consts import API_HOOK_JS
from .url_util import url_allowed


_NET_BUF = {}        # id(page) -> {'buf': 事件缓冲, 'reqs': 发起记录, 'listeners': 回调}

def _request_origin(req, prefixes):
    """Return trusted provenance before accessing payload fields. Missing frame data fails closed."""
    resource = req.resource_type
    if resource not in ('xhr', 'fetch', 'document'):
        return None
    frame = req.frame
    page = frame.page
    page_url, frame_url = page.url, frame.url
    if resource == 'document':
        if not url_allowed(req.url, prefixes):
            return None
        if frame == page.main_frame and page_url == 'about:blank' and frame_url in ('', 'about:blank'):
            return {'init_ts': time.time(), 'frame_url': ''}
    if not url_allowed(page_url, prefixes):
        return None
    parent = frame.parent_frame
    while parent is not None:
        if not url_allowed(parent.url, prefixes):
            return None
        parent = parent.parent_frame
    if not url_allowed(frame_url, prefixes) and not (resource == 'document' and frame_url in ('', 'about:blank')):
        return None
    return {'init_ts': time.time(), 'frame_url': frame_url if url_allowed(frame_url, prefixes) else ''}


def _remember_request(pending, req, prefixes):
    origin = _request_origin(req, prefixes)
    if origin is not None:
        pending[req] = origin
        if len(pending) > 500:
            for oldest in list(pending)[:100]:
                pending.pop(oldest, None)


def _remember_response(pending, buf, resp, prefixes):
    req = resp.request
    start = pending.pop(req, None)
    if start is None:
        return
    if req.resource_type == 'document' and not url_allowed(resp.url, prefixes):
        return
    if req.resource_type != 'document' and not _request_origin(req, prefixes):
        return
    now = time.time()
    buf.append({'_resp': resp, '_req': req, '_ts': now, '_frame_url': start['frame_url'],
                '_init_ts': start['init_ts'], '_duration_ms': int((now - start['init_ts']) * 1000)})


def enable_context_capture(context, prefixes):
    """context 级网络捕获：Playwright 官方 API，自动覆盖 context 内所有 page（含新开 tab）。
    比土法 CDP websocket 靠谱——请求头/响应头/响应体完整，无需手动解析协议。
    返回 (stop_fn, get_events_fn)。
    - stop_fn(): 移除监听
    - get_events_fn(): 读取并清空已捕获事件（含完整字段）

    直接/次生判定（事件级信号，时间窗仅作兜底）：
    - on("request") 记录每个请求的发起时刻 init_ts 与发起 frame URL；
    - on("response") 到达时与 request 记录配对，得到 duration（发起→到达耗时）；
    - _kind 判定优先级：
        ① document → 导航类（次生：由页面跳转触发）；
        ② 发起 frame URL == 请求发起时记录的页面 URL（旧页）→ 直接（同步调用栈内发起）；
        ③ 发起 frame URL == 新页 URL → 次生（新 DOM 加载触发）；
        ④ 无 frame 信号时退回时间窗判定（由调用方按 drain 边界补标）。
    """
    buf, pending_reqs = [], {}

    def on_request(req):
        try:
            _remember_request(pending_reqs, req, prefixes)
        except Exception:
            pass

    def on_response(resp):
        try:
            _remember_response(pending_reqs, buf, resp, prefixes)
        except Exception:
            pass

    context.on("request", on_request)
    context.on("response", on_response)

    def stop():
        try:
            context.remove_listener("request", on_request)
        except Exception:
            pass
        try:
            context.remove_listener("response", on_response)
        except Exception:
            pass

    def get_events():
        evs = list(buf)
        buf.clear()
        out = []
        for e in evs:
            resp = e.get("_resp")
            req = e.get("_req")
            if resp is None or req is None:
                continue
            _ts = e.get("_ts") or 0
            try:
                url = resp.url or ""
            except Exception:
                url = ""
            try:
                method = req.method or "?"
            except Exception:
                method = "?"
            try:
                status = resp.status
            except Exception:
                status = 0
            try:
                rt = req.resource_type or ""
            except Exception:
                rt = ""
            try:
                req_headers = dict(req.headers)
            except Exception:
                req_headers = {}
            try:
                resp_headers = dict(resp.headers)
            except Exception:
                resp_headers = {}
            try:
                post = req.post_data or ""
            except Exception:
                post = ""
            if len(post) > 20000:
                post = post[:20000] + "...(truncated)"
            body = ""
            if status not in (204, 304) and (status < 300 or status >= 400):
                try:
                    body = resp.text() or ""
                except Exception:
                    try:
                        b_bytes = resp.body()
                        body = b_bytes.decode("utf-8", errors="replace") if b_bytes else ""
                    except Exception:
                        body = ""
            # 响应体直读完整内容，进入 append_step 时由 spill_oversize_apis 统一落盘到独立 txt 文件
            out.append({"method": method, "url": url, "params": post, "status": status,
                        "response": body, "req_headers": req_headers, "resp_headers": resp_headers,
                        "resource_type": rt, "ts": _ts,
                        "init_ts": e.get("_init_ts") or 0,
                        "duration_ms": e.get("_duration_ms"),
                        "frame_url": e.get("_frame_url") or ""})
        return out

    return stop, get_events

def enable_network_capture(page, prefixes):
    """对指定受信页挂载网络响应监听（仅 XHR/Fetch），事件写入内存缓冲。
    幂等：重复调用跳过。只允许对白名单受信页调用（隐私铁律）。"""
    if id(page) in _NET_BUF:
        return True
    try:
        buf = []
        pending_reqs = {}
        _NET_BUF[id(page)] = {"buf": buf, "reqs": pending_reqs,
                              "listeners": []}

        def on_request(req):
            try:
                _remember_request(pending_reqs, req, prefixes)
            except Exception:
                pass

        def on_response(resp):
            try:
                _remember_response(pending_reqs, buf, resp, prefixes)
            except Exception:
                pass

        page.on("request", on_request)
        page.on("response", on_response)
        _NET_BUF[id(page)]["listeners"] = [on_request, on_response]
        return True
    except Exception:
        _NET_BUF.pop(id(page), None)
        return False

def drain_cdp_network(page):
    """读取并清空该受信页的网络事件缓冲，返回接口列表。
    所有字段（url/method/status/headers/body）在此（主流程）统一从 Response/Request 对象提取，
    事件回调内只存引用——同步回调内协议调用会失败/阻塞。"""
    entry = _NET_BUF.get(id(page))
    buf = (entry.get("buf") if isinstance(entry, dict) else entry) or []
    if not buf:
        return []
    events = list(buf)
    buf.clear()
    out = []
    for e in events:
        resp = e.get("_resp")
        req = e.get("_req")
        if resp is None or req is None:
            continue
        _ts = e.get("_ts") or time.time()
        try:
            url = resp.url or ""
        except Exception:
            url = ""
        try:
            method = req.method or "?"
        except Exception:
            method = "?"
        try:
            status = resp.status
        except Exception:
            status = 0
        try:
            rt = req.resource_type or ""
        except Exception:
            rt = ""
        try:
            req_headers = dict(req.headers)
        except Exception:
            req_headers = {}
        try:
            resp_headers = dict(resp.headers)
        except Exception:
            resp_headers = {}
        try:
            post = req.post_data or ""
        except Exception:
            post = ""
        if len(post) > 20000:
            post = post[:20000] + "...(truncated)"
        body = ""
        if status not in (204, 304) and (status < 300 or status >= 400):
            try:
                body = resp.text() or ""
            except Exception:
                try:
                    b_bytes = resp.body()
                    body = b_bytes.decode("utf-8", errors="replace") if b_bytes else ""
                except Exception:
                    body = ""
        # 响应体直读完整内容，超限时由 spill_oversize_apis 统一落盘到独立 txt 文件
        out.append({
            "method": method,
            "url": url,
            "params": post,
            "status": status,
            "response": body,
            "req_headers": req_headers,
            "resp_headers": resp_headers,
            "resource_type": rt,
            "ts": _ts,
            "init_ts": e.get("_init_ts") or 0,
            "duration_ms": e.get("_duration_ms"),
            "frame_url": e.get("_frame_url") or "",
        })
    return out

def drain_network_pages(pages):
    """合并清空多个受信页的接口缓冲，按 (method,url) 去重（后到覆盖先到，保留最新响应）。
    用于跨 tab 场景：点击后旧页可能仍有 XHR，新 tab 有页面加载期 XHR。"""
    merged = {}
    for pg in pages:
        for e in drain_cdp_network(pg):
            key = (e.get("method", "?"), e.get("url", ""))
            merged[key] = e
    return list(merged.values())

def inject_api_hook(page):
    """在页面注入 XHR/fetch 拦截器，捕获接口调用。返回是否成功。"""
    try:
        page.evaluate(API_HOOK_JS)
        return True
    except Exception:
        return False

def drain_api_log(page, prefixes):
    """读取并清空页面捕获的接口日志，返回接口列表 [{method,url,params,status}]。
    去重：页面若经历多次 hook 注入（旧版升级/重复注入），同一请求可能被重复记录；
    按 (method, url, params) 去重并保留最后一条，避免报告重复计数。"""
    source_url = page.url
    if page.is_closed() or not url_allowed(source_url, prefixes):
        return []
    try:
        # 清空用 length=0（而非重新赋值），以保留页面内的去重 push 守卫
        result = page.evaluate("() => { const l = window.__apiLog || []; const out = l.slice(); l.length = 0; return out; }")
    except Exception:
        return []
    if page.is_closed() or page.url != source_url:
        return []
    out, seen = [], {}
    for it in (result or []):
        if not isinstance(it, dict):
            continue
        _p = it.get("params")
        if isinstance(_p, (dict, list)):
            try:
                _p = json.dumps(_p, ensure_ascii=False, sort_keys=True)
            except Exception:
                _p = str(_p)
        k = (it.get("method"), it.get("url"), _p)
        if k in seen:
            out[seen[k]] = it          # 后到覆盖先到（保留最新状态码/响应体）
        else:
            seen[k] = len(out)
            out.append(it)
    return out



def mark_api_kind(apis, pre_urls=None, new_urls=None, t_done=None, tolerance_ms=150):
    """事件级直接/次生判定。发起时刻（init_ts）是最强信号：同步处理器内发起的请求，
    其 init_ts 必然贴近操作完成时刻；setTimeout/防抖等异步发起则显著滞后——
    二者都可能发自旧页 frame，因此 frame 信号只做兜底，不能做"直接"的正向依据。
    优先级：
    ① document 类型 → 次生（页面导航触发），打 _nav 标记；
    ② 发起 frame 属操作后新出现的文档 → 次生（新 DOM 触发，强信号，优先于时间容差——
       新文档内的请求即使发起很快，语义上也是"操作引发的次生加载"）；
    ③ 有发起时刻 → 发起 ≤ 操作完成+容差 → 直接（同步发起）；否则次生（异步延迟发起）；
    ④ 无发起时刻（旧监听未挂/配对失败）→ frame ∈ 旧页集合 → 直接（退化兜底）；
    ⑤ 连 frame 都没有 → 按响应到达时刻 + 容差兜底。
    原地修改 apis 内各条目并返回同一列表。"""
    pre = {u.rstrip("/") for u in (pre_urls or []) if u}
    new = {u.rstrip("/") for u in (new_urls or []) if u}
    tolerance = tolerance_ms / 1000.0
    for a in apis or []:
        if "_kind" in a:
            continue
        rt = (a.get("resource_type") or "").lower()
        frame = (a.get("frame_url") or "").rstrip("/")
        init_ts = a.get("init_ts") or 0
        ts = a.get("ts") or 0
        bound = t_done or 0
        if rt == "document":
            a["_kind"] = "indirect"
            a["_nav"] = True
        elif frame and new and frame in new and frame not in pre:
            a["_kind"] = "indirect"
        elif init_ts and bound:
            a["_kind"] = "direct" if init_ts <= bound + tolerance else "indirect"
        elif frame and pre and frame in pre:
            a["_kind"] = "direct"
        elif ts and bound:
            a["_kind"] = "direct" if ts <= bound + tolerance else "indirect"
        else:
            a["_kind"] = "indirect"
    return apis


def dedupe_apis(primary, *shadow_groups, window_s=1.0):
    """跨捕获机制去重：primary（context 级，唯一权威来源）全量保留；
    shadow_groups（页面级 _NET_BUF 等影子捕获）中与 primary 时间邻近的同请求被剔除。
    注意：同一次捕获内的多次真实调用（如轮询）不会被误合并——去重只发生在
    「context 级 vs 影子捕获」之间，不发生在 primary 内部。
    保留信息更全（init_ts 非零）的一条，按发起/到达时间升序返回。"""
    out = list(primary or [])
    for group in shadow_groups:
        for a in (group or []):
            dup = False
            for b in out:
                if (b.get("method") == a.get("method")
                        and b.get("url") == a.get("url")
                        and abs((b.get("ts") or 0) - (a.get("ts") or 0)) <= window_s):
                    dup = True
                    if not b.get("init_ts") and a.get("init_ts"):
                        b.update({k: v for k, v in a.items() if v})
                    break
            if not dup:
                out.append(a)
    out.sort(key=lambda a: (a.get("init_ts") or a.get("ts") or 0))
    return out
