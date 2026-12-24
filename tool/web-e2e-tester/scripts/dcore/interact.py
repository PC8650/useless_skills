# -*- coding: utf-8 -*-
"""页面交互辅助：稳定等待/高亮标注/截图取证/指纹/证据定位"""
import json, os, sys, time, base64
from .session import get_session_meta_file, get_shots_dir, load_state, save_state, save_api_body
from urllib.parse import urljoin
from .url_util import url_matches_prefix
from .observe import install_shared_toast_observer, drain_shared_toasts


# A conservative visual signal, not a business assertion. Include non-text controls,
# media, and embedded applications; do not mistake a script, empty root or busy shell for content.
VISIBLE_CONTENT_JS = r"""() => {
    const body = document.body;
    if (!body || (body.matches('[aria-busy="true"]') ||
            body.querySelector('main[aria-busy="true"], [role="main"][aria-busy="true"], #app[aria-busy="true"], #root[aria-busy="true"]'))) return false;
    if ((body.innerText || '').trim()) return true;
    return Array.from(body.querySelectorAll('img,svg,canvas,video,audio,iframe,input,button,select,textarea,[role="img"]')).some(el => {
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        if (!rect.width || !rect.height || style.visibility !== 'visible' || style.opacity === '0') return false;
        if (el.localName === 'img') return el.complete && el.naturalWidth > 0;
        if (el.localName === 'iframe') return !!(el.getAttribute('srcdoc') || (el.getAttribute('src') && el.getAttribute('src') !== 'about:blank'));
        return true;
    });
}"""


MSG_HOOK_JS = r"""
() => {
  try {
    if (window.__msgHookV) return 'already';
    var app = null;
    try { app = document.querySelector('#app').__vue__; } catch (e) {}
    if (!app || !app.$message) return 'no-vue-message';
    window.__msgLog = [];
    ['error','warning','success','info'].forEach(function(t){
      var orig = app.$message[t].bind(app.$message);
      app.$message[t] = function(m){
        try { window.__msgLog.push(t + ':' + (typeof m === 'object' ? JSON.stringify(m) : String(m)).slice(0,150)); } catch(e) {}
        return orig(m);
      };
    });
    window.__msgHookV = 1;
    return 'hooked';
  } catch (e) { return 'err:' + e.message; }
}
"""

def hook_ui_messages(page):
    """Install a shared ARIA/geometric message observer plus the legacy Vue hook."""
    try:
        install_shared_toast_observer(page, "test")
    except Exception:
        pass
    try:
        return page.evaluate(MSG_HOOK_JS) or ""
    except Exception:
        return ""

def drain_ui_messages(page):
    """Drain shared ARIA/geometric observations and the legacy Vue message log."""
    legacy=[]
    try:
        legacy=page.evaluate("() => { const out=(window.__msgLog || []).slice(0,20); window.__msgLog=[]; return out; }") or []
    except Exception:
        pass
    try:
        observed=drain_shared_toasts(page, "test")
        shared=[item.get("text","") for item in observed if isinstance(item,dict) and item.get("text")]
    except Exception:
        shared=[]
    return list(dict.fromkeys([str(x) for x in legacy+shared if x]))[:30]

def resolve_field_context(page, element_id):
    """fill 专用的字段上下文提取：placeholder + 语义标签（前邻单元格/表单 label）+ 所在行文本。
    用于操作回显，让误瞄（编号漂移后填错框）当场可见。与 resolve_element_label 的泛化标签互补。"""
    try:
        r = page.evaluate(
            r"""(id) => {
                const el = document.querySelector(`[data-agent-id="${id}"]`);
                if (!el) return null;
                let field = '';
                const fi = el.closest('.el-form-item');
                if (fi) { const l = fi.querySelector('.el-form-item__label'); if (l) field = (l.innerText||'').replace(/\s+/g,' ').trim(); }
                if (!field) {
                    const td = el.closest('td');
                    if (td) {
                        let p = td.previousElementSibling;
                        if (p && p.tagName === 'TD') field = (p.innerText||'').replace(/\s+/g,' ').trim();
                        if (!field && td.parentElement) {
                            const first = td.parentElement.querySelector('td');
                            if (first && first !== td) field = (first.innerText||'').replace(/\s+/g,' ').trim();
                        }
                    }
                }
                const tr = el.closest('tr');
                const row = tr ? (tr.innerText||'').replace(/\s+/g,' ').trim().slice(0,30) : '';
                return { ph: (el.placeholder||'').trim().slice(0,20), field: (field||'').slice(0,20), row: row, value: (el.value||'').slice(0,40) };
            }""", element_id)
        return r or {}
    except Exception:
        return {}

def resolve_element_label(page, element_id, console=None):
    """提取元素可读描述（按钮文本/输入框占位/链接文本），审计时看得懂点了什么。
    在操作前调用（click/fill 会改变文本）。返回形如「查询」的短描述。
    对于 input/textarea 控件：提取控件类型语义（「搜索输入栏」/「文本输入栏」），决不提取动态热搜词或随意变动的 placeholder！"""
    try:
        label = page.evaluate(
            r"""(id) => {
                const el = document.querySelector(`[data-agent-id="${id}"]`);
                if (!el) return '';
                const tag = el.tagName.toLowerCase();
                const type = (el.type || '').toLowerCase();
                const name = (el.name || '').toLowerCase();
                const elId = (el.id || '').toLowerCase();
                const cls = (el.className || '').toLowerCase();
                const aria = (el.getAttribute('aria-label') || '').trim();

                // 对于输入框/文本域：优先确定其控件属性，绝不使用动态 placeholder 或 value
                if (tag === 'textarea' || (tag === 'input' && ['text', 'search', '', 'tel', 'email', 'password'].includes(type))) {
                    if (aria && aria.length < 15 && !aria.includes('\n')) return aria;
                    if (name.includes('search') || elId.includes('search') || cls.includes('search') || cls.includes('s_ipt') || cls.includes('chat-input') || elId.includes('chat') || name.includes('wd') || name.includes('kw')) {
                        return ['搜索输入栏', 'Search field'];
                    }
                    if (type === 'password' || name.includes('pass')) return ['密码输入栏', 'Password field'];
                    if (tag === 'textarea') return ['多行输入栏', 'Multiline field'];
                    return ['文本输入栏', 'Text field'];
                }

                // 其它元素（按钮、链接、普通可点击项）：提取按钮文本或 aria 标签
                let t = el.innerText || aria || el.placeholder || el.name || '';
                t = t.replace(/\s+/g, ' ').trim().slice(0, 30);
                if (!t && tag === 'button') return ['按钮', 'Button'];
                if (!t && tag === 'a') return ['链接', 'Link'];
                return t;
            }""", element_id)
        if isinstance(label, list):
            original, english = label
            if console is not None:
                console['label'] = english
            return original
        return (label or '').strip()
    except Exception:
        return ""

STABLE_WAIT_JS = r"""
    (maxMs) => {
    const hasContent = CONTENT_PROBE;
    return new Promise((resolve) => {
        const start = performance.now();
        let lastCount = -1, lastChange = performance.now(), lastContent = false;
        const tick = () => {
            const now = performance.now();
            const ready = document.readyState === 'complete';
            const content = ready && hasContent();
            let count = 0;
            try { count = performance.getEntriesByType('resource').length; } catch(e) {}
            if (count !== lastCount || content !== lastContent) {
                lastCount = count; lastContent = content; lastChange = now;
            }
            if (ready && content && now - lastChange >= 500) {
                resolve('stable');
            } else if (now - start >= maxMs) {
                resolve('timeout');
            } else {
                setTimeout(tick, 120);
            }
        };
        tick();
    });
}
""".replace('CONTENT_PROBE', VISIBLE_CONTENT_JS)

def wait_stable(page, max_ms=4000, allowed=None):
    """等待页面渲染/加载稳定后再截图，避免白板、列表未加载完、弹窗未渲染的证据废片。
    用 Playwright 官方 API：先等 domcontentloaded（DOM 就绪），再短轮询资源数稳定。
    避免 networkidle——会被频繁心跳/长连接（如 websocket、轮询上报）永久挂起。
    判定：DOM 就绪 且 网络资源数 500ms 无新增；最多等 max_ms 兜底。"""
    if allowed and not allowed():
        return "fallback"
    try:
        page.wait_for_load_state("domcontentloaded", timeout=max_ms)
    except Exception:
        pass
    if allowed and not allowed():
        return "fallback"
    try:
        return page.evaluate(STABLE_WAIT_JS, max_ms)
    except Exception:
        return "fallback"

PENDING_JS = r"""
(maxAgeMs) => {
    try {
        const n = window.__net;
        if (!n) return {ready: false};
        const HB = /heartbeat|heart-beat|longpoll|long-poll|comet|\/ws\b|websocket|eventstream|sse|stream|keepalive|zpblog|report|track|monitor|beacon|ping/i;
        const now = performance.now();
        let pending = 0, hb = 0, longconn = 0;
        const pendingUrls = [], longUrls = [];
        for (const k in n.inflight) {
            const it = n.inflight[k] || {};
            const u = it.url || '';
            if (HB.test(u)) { hb++; continue; }
            if (now - (it.t0 || 0) > maxAgeMs) {
                longconn++;
                if (longUrls.length < 10) longUrls.push(u);
                continue;
            }
            pending++;
            if (pendingUrls.length < 10) pendingUrls.push(u);
        }
        // 可见提示扫描（与在飞统计同一次 evaluate 完成，零额外往返）：
        // 这样在接口静默等待期间也能捕获“接口返回后才弹出”的提示（早窗仅覆盖即时提示）。
        let toasts = [];
        try {
            const TSEL = '.el-message, .el-notification, .el-message-box, .ant-message, .ant-notification, .van-toast, .vant-toast, .layui-layer-msg, .toast, .message, .el-message__content, .ant-message-notice, [role="alert"]';
            const out = [];
            document.querySelectorAll(TSEL).forEach(el => {
                const r = el.getBoundingClientRect();
                if (r.width > 0 && r.height > 0) {
                    const t = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
                    if (t && out.indexOf(t) === -1) out.push(t);
                }
            });
            toasts = out.slice(0, 5);
        } catch (e) { toasts = []; }
        return {ready: true, pending: pending, hb: hb, longconn: longconn,
                pending_urls: pendingUrls, longconn_urls: longUrls,
                quiet: Math.round(now - (n.lastDone || 0)),
                inflight: Object.keys(n.inflight).length,
                toasts: toasts};
    } catch (e) { return {ready: false}; }
}
"""

def wait_network_quiet(page, quiet_ms=500, max_ms=2500, long_ms=8000):
    """等待**业务接口**静默：在飞业务请求归零且持续 quiet_ms 无新完成。
    与 wait_stable（资源数轮询）互补：直接判定接口是否“调用完成（无论成败）”。
    - 心跳/长连接不计入判定（否则永远等不到静默；已实测百度 zpblog 心跳干扰）；
    - 在飞时长超过 long_ms 的请求按长连接剔除；
    - 硬上限 max_ms，超时即返回（调用方据此截图取证，对应需求 1.2）。
    返回: {status: 'quiet'|'timeout'|'hook_missing', pending, quiet, hb, longconn}
    """
    deadline = time.time() + max_ms / 1000.0
    while True:
        st = page.evaluate(PENDING_JS, long_ms)
        if not st or not st.get("ready"):
            return {"status": "hook_missing", "pending": 0, "quiet": 0, "hb": 0, "longconn": 0}
        if st.get("pending", 0) == 0 and st.get("quiet", 0) >= quiet_ms:
            return {"status": "quiet", "pending": 0, "quiet": st.get("quiet", 0),
                    "hb": st.get("hb", 0), "longconn": st.get("longconn", 0)}
        if time.time() >= deadline:
            return {"status": "timeout", "pending": st.get("pending", 0),
                    "quiet": st.get("quiet", 0), "hb": st.get("hb", 0),
                    "longconn": st.get("longconn", 0)}
        page.wait_for_timeout(100)

def drain_until_network_quiet(page, cdp_get, max_ms=2500, quiet_ms=450, long_ms=8000,
                              on_toast=None, allowed=None):
    """等待业务接口静默，然后**一次性** drain CDP 缓冲，返回 (接口列表, status, 静默信息)。
    关键：_cdp_get() 会对缓冲里每个响应同步读 resp.text()（含大文档体），开销很大；
    因此循环内只做廉价静默判定（page.evaluate 查 __net），仅在静默/超时后 drain 一次，
    避免“每轮轮询都 drain”把开销乘以轮数（实测 click op+net 曾达 5.18s）。
    on_toast: 可选回调，轮询中首次发现可见提示时调用（传提示文本列表），仅触发一次；
              使提示探测复用既有轮询（零额外往返），并能捕获“接口返回后才弹出”的提示。
    """
    t0 = time.time()
    deadline = t0 + max_ms / 1000.0
    collected = []
    status = "timeout"
    info = {"pending": 0, "hb": 0, "longconn": 0, "quiet": 0}
    while True:
        if allowed and not allowed():
            return [], "scope_changed", {}
        st = page.evaluate(PENDING_JS, long_ms)
        if allowed and not allowed():
            return [], "scope_changed", {}
        if st and st.get("ready"):
            info = st
            # 提示探测复用本次往返（零额外开销），首次命中即回调（仅一次）
            if on_toast and st.get("toasts"):
                try:
                    on_toast(st.get("toasts"))
                except Exception:
                    pass
                on_toast = None
            if st.get("pending", 0) == 0 and st.get("quiet", 0) >= quiet_ms:
                # 有请求在飞超过 long_ms 阈值 → 判为“超阈值未响应”，不再干等到 max_ms，
                # 立即结束并交由调用方截图取证（需求 1.2）
                status = "pending" if st.get("longconn", 0) > 0 else "quiet"
                break
        else:
            # hook 不可用（如新开 tab 未注入）：退化为“无新事件且过 quiet_ms 即停”；
            # 此时 PENDING_JS 不返回 toasts，用独立探测兜底提示捕获
            if on_toast:
                try:
                    _tts = page.evaluate(TOAST_JS)
                    if _tts:
                        on_toast(_tts)
                        on_toast = None
                except Exception:
                    pass
            if (time.time() - t0) * 1000 >= quiet_ms:
                status = "quiet"
                break
        if time.time() >= deadline:
            status = "timeout"
            break
        page.wait_for_timeout(120)
    _t_d = time.time()
    collected = (cdp_get() or []) if cdp_get else []
    if os.environ.get("AGENT_DEBUG"):
        print(f"DBG drain: wait={_t_d - t0:.2f}s status={status} drain={time.time() - _t_d:.2f}s got={len(collected)}",
              file=sys.stderr)
    return collected, status, info

def wait_subframes_loaded(page, session_id, max_ms=8000):
    """主文档稳定后，仅等待命中会话白名单的子 iframe。
    wait_stable 通过时 iframe 内容可能仍在加载，截图会截到 iframe 加载态。
    - 仅等待业务子应用框架；外部 iframe（如登录扫码 QR）不等待；
    - 总时长有界（max_ms），逐框架 load 等待有界，不做资源计数循环。"""
    import time as _t
    try:
        with open(get_session_meta_file(session_id), "r", encoding="utf-8") as f:
            prefixes = json.load(f).get("prefixes", [])
    except Exception:
        prefixes = []
    # Only explicitly trusted frames can affect screenshot readiness.
    deadline = _t.monotonic() + max_ms / 1000.0
    last_sig = None
    stable_rounds = 0
    while True:
        if page.is_closed() or not any(url_matches_prefix(page.url, p) for p in prefixes):
            return "unknown"
        try:
            frames = [fr for fr in page.frames if fr != page.main_frame]
        except Exception:
            return "unknown"
        # 帧集合签名：SPA 路由切换时业务 iframe 可能迟于主文档插入，
        # 帧集合连续 2 次采样（约 400ms）不变才视为不再有新框架出现
        sig = tuple(sorted((fr.url or "about:blank") for fr in frames))
        if sig == last_sig:
            stable_rounds += 1
        else:
            stable_rounds = 0
            last_sig = sig
        pending = []
        awaiting_commit = False
        def in_scope(url):
            return any(url_matches_prefix(url, p) for p in prefixes)
        for fr in frames:
            parent = fr.parent_frame
            while parent is not None and in_scope(parent.url):
                parent = parent.parent_frame
            if parent is not None:
                continue
            u = fr.url or ""
            if not u or u == "about:blank":
                # A child with a known business src is not ready merely because it has not committed yet.
                try:
                    src = fr.frame_element().get_attribute("src", timeout=100)
                    awaiting_commit |= bool(src and src != "about:blank" and in_scope(urljoin(page.url, src)))
                except Exception:
                    pass
                continue
            if in_scope(u):
                pending.append(fr)
        done = not awaiting_commit
        for fr in pending:
            remaining = deadline - _t.monotonic()
            if remaining <= 0:
                return "timeout"
            try:
                fr.wait_for_load_state("load", timeout=min(1200, max(1, int(remaining * 1000))))
            except Exception:
                done = False
        if done and stable_rounds >= 2:
            return "stable"
        remaining = deadline - _t.monotonic()
        if remaining <= 0:
            return "timeout"
        try:
            # Playwright's sync event queue is not pumped by time.sleep().
            page.wait_for_timeout(min(200, max(1, int(remaining * 1000))))
        except Exception:
            return "unknown"

def highlight_element(page, element_id):
    """操作前：滚动元素到视口中心 + 红色描边高亮，让证据截图肉眼可见点了哪里。
    返回 True 表示元素已高亮（截图后需清除）。"""
    try:
        return bool(page.evaluate(
            r"""(id) => {
                const el = document.querySelector(`[data-agent-id="${id}"]`);
                if (!el) return false;
                el.scrollIntoView({block: 'center', inline: 'center'});
                el.__agentOrig = {outline: el.style.outline, shadow: el.style.boxShadow, radius: el.style.borderRadius};
                el.style.outline = '3px solid #ff4d4f';
                el.style.boxShadow = '0 0 0 6px rgba(255,77,79,.35)';
                el.style.borderRadius = '3px';
                return true;
            }""", element_id))
    except Exception:
        return False

def clear_highlight(page, element_id):
    """截图后清除高亮描边，恢复元素原样式"""
    try:
        page.evaluate(
            r"""(id) => {
                const el = document.querySelector(`[data-agent-id="${id}"]`);
                if (!el || !el.__agentOrig) return;
                el.style.outline = el.__agentOrig.outline || '';
                el.style.boxShadow = el.__agentOrig.shadow || '';
                el.style.borderRadius = el.__agentOrig.radius || '';
                delete el.__agentOrig;
            }""", element_id)
    except Exception:
        pass

def annotate_page(page, seq, purpose="", nav=None):
    """截图前在页面顶部注入上下文标注条（步骤号/目的/导航），
    解决'看截图不知道在看什么'的审计问题。返回标注条 id 供事后移除。"""
    try:
        text = f"#{seq}"
        if nav:
            text += f" | 导航: {' > '.join(nav)}"
        if purpose:
            text += f" | 目的: {purpose[:80]}"
        page.evaluate(
            r"""(txt) => {
                const old = document.getElementById('__agent_annot');
                if (old) old.remove();
                const d = document.createElement('div');
                d.id = '__agent_annot';
                d.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:2147483647;'
                    + 'background:rgba(255,77,79,.92);color:#fff;font:bold 13px/1.8 "Microsoft YaHei",monospace;'
                    + 'padding:3px 12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;';
                d.textContent = txt;
                document.body.appendChild(d);
            }""", text)
        return True
    except Exception:
        return False

def clear_annotation(page):
    """截图后移除标注条，不污染被测页面"""
    try:
        page.evaluate("() => { const d = document.getElementById('__agent_annot'); if (d) d.remove(); }")
    except Exception:
        pass

# 截图等待分档：按场景选择等待强度，避免“本地交互也跑导航级全链等待”（需求 2.1）
WAIT_NONE = 0     # 立即截图（Toast 等时效性极强的取证）

WAIT_LOCAL = 1    # 本地交互（输入/下拉/勾选）：仅等极短 UI 稳定窗，不轮询资源、不等子 iframe

WAIT_NAV = 2      # 进入新页面/导航：DOM 就绪 + 资源静默 + 业务子 iframe 就绪

# 本地交互的“UI 收尾”探针：等新增动画跑完（有界 maxMs），替代盲等固定时长，
# 使下拉/提示等带过渡动画的控件不会截到半开中间态（需求 2.1 与证据质量兼得）。
SETTLE_JS = r"""
(maxMs) => new Promise(r => {
    const t0 = performance.now();
    const hasContent = CONTENT_PROBE;
    const step = () => {
        let running = 0;
        try {
            running = (document.getAnimations ? document.getAnimations() : [])
                .filter(a => a.playState === 'running').length;
        } catch (e) { running = 0; }
        if (running === 0 || performance.now() - t0 > maxMs) {
            r({ready: document.readyState === 'complete' && hasContent(), settled: running === 0, anims: running});
            return;
        }
        setTimeout(step, 50);
    };
    step();
})
""".replace('CONTENT_PROBE', VISIBLE_CONTENT_JS)


def _prepare_shot(page, session_id, wait_mode, allowed=None):
    """Return observed readiness, independently of whether a PNG can be captured."""
    mode = wait_mode
    if mode == WAIT_NONE:
        return {"status": "not_checked", "mode": "immediate"}
    started_url = page.url
    if mode == WAIT_LOCAL:
        try:
            local = page.evaluate(SETTLE_JS, 400)
        except Exception:
            local = {}
        if local and local.get("ready") and page.url == started_url:
            return {"status": "ready" if local.get("settled") else "timeout", "mode": "local",
                    "document": "visible", "animations": "settled" if local.get("settled") else "running"}
        mode = WAIT_NAV
    if allowed and not allowed():
        return {"status": "page_unavailable"}
    document = wait_stable(page, max_ms=2000 if wait_mode == WAIT_LOCAL else 2500, allowed=allowed)
    if allowed and not allowed():
        return {"status": "page_unavailable"}
    frames = wait_subframes_loaded(page, session_id, max_ms=2500)
    if page.url != started_url:
        return {"status": "unknown", "mode": "navigation", "document": document,
                "frames": frames, "reason": "url_changed_during_wait"}
    outcome = "ready" if document == frames == "stable" else (
        "timeout" if "timeout" in (document, frames) else "unknown")
    return {"status": outcome, "mode": "navigation", "document": document, "frames": frames}


def _authorized_shot_page(page, session_id):
    try:
        with open(get_session_meta_file(session_id), encoding="utf-8") as meta:
            prefixes = json.load(meta).get("prefixes", [])
        return not page.is_closed() and any(url_matches_prefix(page.url, p) for p in prefixes)
    except (OSError, ValueError):
        return False


def _locate_after_wait(page, evidence, max_ms=1200, allowed=None):
    # Retry only explicit evidence, without repeating user actions or extending normal screenshots.
    deadline = time.monotonic() + max_ms / 1000
    evidence_info = locate_evidence(page, evidence)
    while (not evidence_info.get("found") or not evidence_info.get("inViewport")) and time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            page.wait_for_timeout(min(120, max(1, int(remaining * 1000))))
        except Exception:
            break
        if allowed and not allowed():
            return {"found": False, "reason": "page_unavailable"}
        evidence_info = locate_evidence(page, evidence)
    return evidence_info


def capture_shot(page, session_id, seq, purpose="", nav=None, wait=True, element_id=None,
                 wait_mode=None, prepared=False, allowed=None, element_handle=None):
    """捕获当前页面截图作为证据，返回相对 res/ 的文件名。
    流程：按 wait_mode 等待 → 若指定 element_id 则滚动到该元素 → **激活标签页(提速关键)**
    → 顶部标注条 → 截图 → 清理标注。
    - wait_mode: WAIT_NONE / WAIT_LOCAL / WAIT_NAV；缺省按 wait 兼容（False→NONE，其余 LOCAL）
    - 速度关键：非激活 tab 的合成器不产出新帧，Playwright 截图（fromSurface=true）会等帧阻塞
      （实测 1.7~5s 甚至超时）；bring_to_front() 后稳定 0.12~0.15s，提速约 30 倍。
    - 权衡：会激活标签页/抬高测试窗口（可视巡检场景可接受，已在文档说明）。"""
    shots_dir = get_shots_dir(session_id)
    os.makedirs(shots_dir, exist_ok=True)
    fname = f"shot_{seq:04d}.png"
    if wait_mode is None:
        wait_mode = WAIT_LOCAL if wait else WAIT_NONE
    _t_w0 = time.time()
    if not prepared:
        _prepare_shot(page, session_id, wait_mode)
    if os.environ.get("AGENT_DEBUG"):
        print(f"DBG shot#{seq}: wait_mode={wait_mode} wait={time.time()-_t_w0:.2f}s", file=sys.stderr)
    # 定位到目标元素：若验证对象不在视口，先滚动到它（Playwright 官方 API），
    # 确保截图能看到验证对象（滚动滚轮/打开弹窗/切换页内 tab 由调用方先完成）
    if element_handle is not None:
        try:
            element_handle.scroll_into_view_if_needed(timeout=800)
        except Exception:
            pass  # The source document/element no longer exists; never retarget by ID.
    elif element_id is not None:
        # 短超时 + 存在性预检：点击跳转后 data-agent-id 属于旧页面、新文档中不存在，
        # 原实现在此白等满 3000ms 超时（实测 capture 4.57s 中约 3.2s 即此）。
        _t_sc = time.time()
        try:
            loc = page.locator(f'[data-agent-id="{element_id}"]')
            if loc.count() > 0:
                loc.first.scroll_into_view_if_needed(timeout=800)
        except Exception:
            pass
        if os.environ.get("AGENT_DEBUG"):
            print(f"DBG shot#{seq}: scroll={time.time()-_t_sc:.2f}s", file=sys.stderr)
    # 【截图提速·关键】激活标签页：非激活 tab 的合成器不产出新帧，Playwright 截图等待帧而阻塞；
    # 实测 bring_to_front 后由 1.7~5s（甚至超时）降至 0.12~0.15s。标注注入亦需在激活后进行。
    try:
        page.bring_to_front()
    except Exception:
        pass
    if allowed and not allowed():
        return None
    _t_a0 = time.time()
    annotate_page(page, seq, purpose, nav)
    _t_s0 = time.time()
    try:
        # 不再传 animations="disabled"：该参数会走“快进动画”分支且证据无收益（实测非瓶颈）；
        # timeout 收敛到 3000ms，避免异常态下长时间阻塞（慢则交给 CDP 兜底）。
        if allowed and not allowed():
            return None
        image = page.screenshot(timeout=3000, caret="hide", full_page=False)
        if os.environ.get("AGENT_DEBUG"):
            _now = time.time()
            print(f"DBG shot#{seq}: mode={wait_mode} wait={_t_a0 - _t_w0:.2f}s annotate={_t_s0 - _t_a0:.2f}s "
                  f"shot={_now - _t_s0:.3f}s total={_now - _t_w0:.2f}s", file=sys.stderr)
    except Exception as e:
        # Preserve CDP fallback; keep bytes in memory until the page scope is rechecked.
        cdp = None
        try:
            if allowed and not allowed():
                return None
            cdp = page.context.new_cdp_session(page)
            cdp.send("Emulation.setFocusEmulationEnabled", {"enabled": True})
            cdp.send("Emulation.setVisibleSize", {"width": 1366, "height": 850})
            cdp.send("Page.bringToFront")
            r = cdp.send("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": True, "fromSurface": False})
            image = base64.b64decode(r["data"])
        except Exception as e2:
            print(f"WARN: No screenshot for step #{seq} (Playwright: {type(e).__name__}; CDP fallback: {type(e2).__name__}).")
            return None
        finally:
            if cdp is not None:
                try:
                    cdp.detach()
                except Exception:
                    pass
    finally:
        if not allowed or allowed():
            clear_annotation(page)
    if allowed and not allowed():
        return None
    try:
        with open(os.path.join(shots_dir, fname), "wb") as stream:
            stream.write(image)
    except OSError:
        print(f"WARN: Could not save screenshot for step #{seq}.")
        return None
    return fname

def capture_shot_dedup(page, session_id, seq, purpose="", nav=None, element_id=None,
                       wait_mode=None, evidence=None, dedup=True, force=False, readiness=None,
                       element_handle=None):
    """统一截图入口（所有命令共用）：指纹去重 + 证据定位 + 可见性校验。

    解决两类问题：
    1. **重复截图**：同一页面无操作/无输入/可观察元素无变化时反复截图（诊断类 js 命令尤甚）。
       指纹（URL + 可见元素含 value + 正文前缀）与上次实际截图相同 → 跳过截图，
       记 shot_skipped=True（元素清单/接口采集照常保留，不丢审计信息）。
    2. **证据不可见**：截图只截当前视口，目标证据可能在列表末页/视口外，截图中看不到。
       传入 evidence 时先定位 → 滚动到视口中心 → 高亮 → 校验可见性，再截图。

    参数：
    - dedup: 是否启用指纹去重。只读命令（js/dump/check_style）用 True；
      act/verify 等「动作与结论证据」用 False，保证每步都有独立截图。
    - force: 强制截图（Toast 时效取证等），优先级高于 dedup。
    - evidence: 证据定位表达式，支持
        "css:<选择器>" / "text:<文本>" / "<数字>"（data-agent-id）/ 裸文本

    返回 (shot_name, skipped, evidence_info)：
    - shot_name: 截图文件名；跳过时为 None
    - skipped: 是否因页面无变化而跳过截图
    - evidence_info: 证据定位结果（未传 evidence 时为 None）
    """
    evidence_info = None
    allowed = lambda: _authorized_shot_page(page, session_id)
    if not allowed():
        if readiness is not None:
            readiness.update(status="page_unavailable", captured=False)
        return None, False, None
    mode = WAIT_LOCAL if wait_mode is None else wait_mode
    if mode == WAIT_LOCAL and load_state(session_id).get("last_ready_shot_url") != page.url:
        # A first shot or an observed URL change (including SPA hash navigation) needs nav-grade checks.
        mode = WAIT_NAV
    observed = _prepare_shot(page, session_id, mode, allowed=allowed)
    observed["url"] = page.url
    evidence_touched = False
    try:
        if not allowed():
            observed = {"status": "page_unavailable", "captured": False}
            return None, False, None
        if evidence:
            evidence_touched = True
            evidence_info = _locate_after_wait(page, evidence, allowed=allowed)
            if not allowed():
                observed = {"status": "page_unavailable", "captured": False}
                return None, False, None
            observed["target"] = ("visible" if evidence_info.get("inViewport") else
                                  "not_in_viewport" if evidence_info.get("found") else "not_found")
            if observed["status"] == "ready" and observed["target"] != "visible":
                observed["status"] = "target_missing"
        # Only ready evidence can be skipped or used as the next dedup reference.
        fingerprint = page_fingerprint(page) if observed["status"] == "ready" else ""
        if dedup and not (force or evidence) and fingerprint:
            state = load_state(session_id)
            if (state.get("last_ready_shot_url") == page.url and
                    state.get("last_shot_fp") == fingerprint):
                observed.update(status="skipped_unchanged", captured=False)
                return None, True, evidence_info
        if page.url != observed["url"]:
            observed.update(status="unknown", reason="url_changed_after_wait", url=page.url)
            fingerprint = ""
        if not allowed():
            observed = {"status": "page_unavailable", "captured": False}
            return None, False, None
        shot_name = capture_shot(page, session_id, seq, purpose=purpose, nav=nav,
                                 element_id=None if evidence else element_id, wait_mode=mode, prepared=True,
                                 allowed=allowed, element_handle=None if evidence else element_handle)
        if not allowed():
            observed = {"status": "page_unavailable", "captured": False}
            return None, False, None
        observed["captured"] = bool(shot_name)
        if not shot_name:
            observed["readiness_before_capture"] = observed["status"]
            observed["status"] = "capture_failed"
        elif page.url != observed["url"]:
            observed["status"] = "unknown"
            observed["reason"] = "url_changed_during_capture"
            observed["url"] = page.url
        elif fingerprint and observed["status"] == "ready":
            try:
                state = load_state(session_id)
                state["last_shot_fp"] = fingerprint
                state["last_ready_shot_url"] = page.url
                save_state(session_id, state)
            except Exception:
                pass
        return shot_name, False, evidence_info
    finally:
        if evidence_touched and allowed():
            clear_evidence_highlight(page)
        if readiness is not None:
            readiness.update(observed)

TOAST_JS = r"""
() => {
    try {
        const sels = ['.el-message', '.el-notification', '.el-message-box', '.ant-message',
                      '.ant-notification', '.van-toast', '.vant-toast', '.layui-layer-msg',
                      '.toast', '.message', '.el-message__content', '.ant-message-notice', '[role="alert"]'];
        const out = [];
        for (const s of sels) {
            document.querySelectorAll(s).forEach(el => {
                const r = el.getBoundingClientRect();
                if (r.width > 0 && r.height > 0) {
                    const t = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
                    if (t && out.indexOf(t) === -1) out.push(t);
                }
            });
        }
        return out.slice(0, 5);
    } catch (e) { return []; }
}
"""

def capture_shot_file(page, session_id, fname, allowed=None):
    """Capture short-lived evidence without saving bytes if the page leaves scope."""
    allowed = allowed or (lambda: _authorized_shot_page(page, session_id))
    if not allowed():
        return None
    try:
        page.bring_to_front()
    except Exception:
        pass
    if not allowed():
        return None
    try:
        image = page.screenshot(timeout=3000, caret="hide", full_page=False)
        if not allowed():
            return None
        shots_dir = get_shots_dir(session_id)
        os.makedirs(shots_dir, exist_ok=True)
        with open(os.path.join(shots_dir, fname), 'wb') as stream:
            stream.write(image)
        return fname
    except Exception:
        return None

def save_dump_text(session_id, seq, ui_text):
    """dump 的元素清单同步存档为文本证据（截图看不见的 DOM 信息在文本里可审计、可搜索）。
    返回存档文件名。"""
    shots_dir = get_shots_dir(session_id)
    os.makedirs(shots_dir, exist_ok=True)
    fname = f"dump_{seq:04d}.txt"
    try:
        with open(os.path.join(shots_dir, fname), "w", encoding="utf-8") as f:
            f.write(ui_text or "")
        return fname
    except Exception:
        return None

FP_JS = r"""
() => {
    try {
        const vis = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
        const nodes = [...document.querySelectorAll('button,input,select,textarea,a,[role="button"],[role="tab"]')]
            .filter(vis).slice(0, 300)
            .map(el => {
                const tag = el.tagName;
                // 表单控件的“当前值”必须显式纳入：它不体现在 innerText，也不进入 body.innerText，
                // 否则 fill 改变输入内容后会被误判为“页面无变化”，从而漏截证据。
                const val = (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT')
                    ? ((el.value == null ? '' : el.value) + '') : '';
                const lab = (el.innerText || el.placeholder || el.name || '')
                    .replace(/\s+/g, ' ').trim().slice(0, 40);
                return tag + '|' + val.replace(/\s+/g, ' ').slice(0, 80) + '|' + lab;
            });
        const text = (document.body && document.body.innerText ? document.body.innerText : '')
            .replace(/\s+/g, ' ').slice(0, 3000);
        const s = location.href + '||' + nodes.join('~') + '||' + text;
        let h = 0;
        for (let i = 0; i < s.length; i++) { h = ((h << 5) - h + s.charCodeAt(i)) | 0; }
        return location.href + '#' + nodes.length + '#' + h;
    } catch (e) { return ''; }
}
"""


def page_fingerprint(page):
    """页面内容指纹：URL + 可见交互元素清单 + 正文前缀 的哈希。
    用于需求 1.4「操作前页面无变化则不重复截图」：只有元素或内容真正变化才重新截图。"""
    try:
        return page.evaluate(FP_JS) or ""
    except Exception:
        return ""

# 证据定位探针：把目标证据滚动到视口中心 + 红框/底色高亮，并回报可见性。
# 解决「截图只截当前视口，证据在列表末页/视口外 → 截图中看不到」的问题。
# 支持定位表达式：css:<选择器> / text:<文本> / <数字>(data-agent-id) / 裸文本
EVIDENCE_JS = r"""
(expr) => {
    try {
        const HL = '__agent_evidence_hl';
        // 先清理上一轮高亮
        document.querySelectorAll('[' + HL + ']').forEach(el => {
            el.style.outline = el.getAttribute(HL + '_outline') || '';
            el.style.backgroundColor = el.getAttribute(HL + '_bg') || '';
            el.removeAttribute(HL); el.removeAttribute(HL + '_outline'); el.removeAttribute(HL + '_bg');
        });
        const vis = (el) => {
            const r = el.getBoundingClientRect();
            const s = window.getComputedStyle(el);
            return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
        };
        let target = null, how = '';
        const e = (expr || '').trim();
        if (e.indexOf('css:') === 0) {
            const sel = e.slice(4).trim();
            const list = [...document.querySelectorAll(sel)].filter(vis);
            target = list[0] || null; how = 'css';
        } else if (e.indexOf('text:') === 0) {
            const kw = e.slice(5).trim();
            const all = [...document.querySelectorAll('td,th,li,tr,div,span,a,p,label,h1,h2,h3,h4')].filter(vis);
            // 优先取「文本完全等于关键词」的最小元素，其次取包含关键词的最小元素
            let exact = null, contains = null;
            for (const el of all) {
                const t = (el.innerText || '').replace(/\s+/g, ' ').trim();
                if (!t) continue;
                if (t === kw) { if (!exact || t.length < (exact.innerText || '').length) exact = el; }
                else if (t.indexOf(kw) >= 0) { if (!contains || t.length < (contains.innerText || '').length) contains = el; }
            }
            target = exact || contains; how = 'text';
        } else if (/^\d+$/.test(e)) {
            target = document.querySelector('[data-agent-id="' + e + '"]'); how = 'agent-id';
        } else if (e) {
            const all = [...document.querySelectorAll('td,th,li,tr,div,span,a,p,label')].filter(vis);
            let contains = null;
            for (const el of all) {
                const t = (el.innerText || '').replace(/\s+/g, ' ').trim();
                if (t && t.indexOf(e) >= 0) { if (!contains || t.length < (contains.innerText || '').length) contains = el; }
            }
            target = contains; how = 'bare-text';
        }
        if (!target) return {found: false, how: how, expr: e};
        // 滚动到视口中心（block:center 保证上下留白，截图上下文完整）
        try { target.scrollIntoView({block: 'center', inline: 'nearest'}); } catch (err) {}
        // 高亮：红框 + 浅黄底（与 act 的元素高亮风格一致）
        target.setAttribute(HL, '1');
        target.setAttribute(HL + '_outline', target.style.outline || '');
        target.setAttribute(HL + '_bg', target.style.backgroundColor || '');
        target.style.outline = '3px solid red';
        target.style.backgroundColor = '#fff3cd';
        const r = target.getBoundingClientRect();
        const inView = r.top >= 0 && r.bottom <= window.innerHeight && r.left >= 0 && r.right <= window.innerWidth;
        return {
            found: true, how: how, expr: e, inViewport: inView,
            top: Math.round(r.top), bottom: Math.round(r.bottom),
            vh: window.innerHeight, vw: window.innerWidth,
            text: (target.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 120)
        };
    } catch (err) { return {found: false, error: String(err)}; }
}
"""

def locate_evidence(page, evidence):
    """定位证据到视口可见并高亮，返回定位结果字典（供步骤 extra 记录）。
    定位失败不抛异常（不阻断主流程），仅回报 found=False 供审计。"""
    try:
        info = page.evaluate(EVIDENCE_JS, evidence)
        if isinstance(info, dict):
            if info.get("found") and not info.get("inViewport"):
                # 滚动后仍未完全落入视口（如元素高于视口）→ 再尝试一次顶部对齐
                try:
                    page.evaluate(
                        "(e) => { const t = document.querySelector('[data-agent-id=\"" + e + "\"]'); if (t) t.scrollIntoView({block:'start'}); }",
                        evidence if evidence.isdigit() else "")
                except Exception:
                    pass
            return info
        return {"found": False, "raw": str(info)[:200]}
    except Exception as e:
        return {"found": False, "error": f"{type(e).__name__}: {e}"}

def clear_evidence_highlight(page):
    """清除证据高亮，不污染被测页面"""
    try:
        page.evaluate(
            r"""() => {
                const HL = '__agent_evidence_hl';
                document.querySelectorAll('[' + HL + ']').forEach(el => {
                    el.style.outline = el.getAttribute(HL + '_outline') || '';
                    el.style.backgroundColor = el.getAttribute(HL + '_bg') || '';
                    el.removeAttribute(HL); el.removeAttribute(HL + '_outline'); el.removeAttribute(HL + '_bg');
                });
            }""")
    except Exception:
        pass

