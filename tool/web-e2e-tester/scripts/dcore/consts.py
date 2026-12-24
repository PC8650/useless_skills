# -*- coding: utf-8 -*-
"""常量与内嵌 JS 片段（会话目录、接口 hook、等待/指纹/证据定位脚本等）"""
import os, tempfile


# 运行时临时数据主目录 (位于 Windows %TEMP% 下，无需管理员特权)
SESSION_BASE_DIR = os.path.join(tempfile.gettempdir(), "agent_web_e2e_sessions")

os.makedirs(SESSION_BASE_DIR, exist_ok=True)

API_HOOK_JS = r"""
() => {
    // 【幂等升级】当前版本已注入则直接返回；若页面为旧版注入（window.__apiLog 已存在但无 __net），
    // 必须先还原原始 XHR/fetch 方法再重新包装，否则重复包装会让 __apiLog 重复记录。
    // ⚠️ 维护约束：任何对本体 hook 逻辑的修改都必须同步递增下方 __apiHookV，
    //    否则已注入页面会命中 'already' 而继续使用旧逻辑。
    if (window.__apiHookV === 3 && window.__net) return 'already';
    try {
        if (window.__origXHR) {
            XMLHttpRequest.prototype.open = window.__origXHR.open;
            XMLHttpRequest.prototype.send = window.__origXHR.send;
        }
        if (window.__origFetch) { window.fetch = window.__origFetch; }
    } catch (e) {}
    window.__apiLog = [];
    // 页面内去重守卫：旧版 hook 与本版 hook 可能同时包装过 XHR/fetch，使同一请求被 push 两次。
    // 把 push 换成按 (method,url,params) 去重的版本，则旧包装的记录同样被去重，
    // 保证 __apiLog 原样无重复（不依赖下游清洗）。
    (function () {
        const arr = window.__apiLog;
        const seen = new Set();
        const raw = Array.prototype.push.bind(arr);
        arr.push = function (it) {
            try {
                const k = (it && it.method) + '|' + (it && it.url) + '|' + ((it && it.params) || '');
                if (seen.has(k)) return arr.length;
                seen.add(k);
            } catch (e) {}
            return raw(it);
        };
    })();
    const record = (method, url, params, status, response) => {
        window.__apiLog.push({method, url, params, status, response});
    };
    // 相对路径解析为绝对 URL（如 /sugrec?... -> https://host/sugrec?...）
    const absUrl = (u) => { try { return new URL(u, location.href).href; } catch(e) { return u; } };
    // —— 业务接口“在飞”统计（供 wait_network_quiet 判定接口是否已全部完成）——
    window.__net = { inflight: {}, seq: 0, lastDone: performance.now() };
    const netBegin = (u) => {
        try {
            const id = ++window.__net.seq;
            window.__net.inflight[id] = { url: String(u || ''), t0: performance.now() };
            return id;
        } catch(e) { return -1; }
    };
    const netEnd = (id) => {
        try {
            if (id >= 0) delete window.__net.inflight[id];
            window.__net.lastDone = performance.now();
        } catch(e) {}
    };
    // 拦截 XHR
    const origOpen = XMLHttpRequest.prototype.open;
    const origSend = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function(m, u) {
        this.__m = m; this.__u = u;
        return origOpen.apply(this, arguments);
    };
    XMLHttpRequest.prototype.send = function(body) {
        const __nid = netBegin(absUrl(this.__u));
        this.addEventListener('loadend', () => {
            try {
                let resp = '';
                try { resp = this.responseText || ''; } catch(e) {}
                record(this.__m, absUrl(this.__u), body || '', this.status, this.responseText || '');
            } catch(e) {}
            netEnd(__nid);
        });
        return origSend.apply(this, arguments);
    };
    window.__origXHR = { open: origOpen, send: origSend };
    // 拦截 fetch
    const origFetch = window.fetch;
    window.fetch = function(input, init) {
        const method = (init && init.method) || (input && input.method) || 'GET';
        const url = typeof input === 'string' ? input : (input && input.url) || '';
        const body = (init && init.body) || '';
        const __nid = netBegin(absUrl(url));
        return origFetch.apply(this, arguments).then(resp => {
            try {
                const cloned = resp.clone();
                cloned.text().then(t => {
                    record(method, absUrl(url), body, resp.status, (t || ''));
                }).catch(() => {
                    record(method, absUrl(url), body, resp.status, '');
                });
            } catch(e) {}
            netEnd(__nid);
            return resp;
        }, err => {
            netEnd(__nid);
            throw err;
        });
    };
    window.__origFetch = origFetch;
    window.__apiHookV = 3;   // 版本号：修改 hook 逻辑时必须递增（与上方守卫保持一致）
    return 'installed';
}
"""

# 接口响应体/请求体内联阈值：超过则落盘为独立证据文件，记录内只留引用+预览
API_BODY_INLINE_LIMIT = 20000

API_BODY_PREVIEW = 2000

