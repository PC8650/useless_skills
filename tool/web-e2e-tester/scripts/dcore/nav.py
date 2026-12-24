# -*- coding: utf-8 -*-
"""导航面包屑（人工设置 + 自动探测）"""
from .session import append_step, get_session_meta_file, load_state, save_state
from .url_util import url_allowed
import json


def set_nav(session_id, nav_str):
    """显式设置当前页面导航面包屑（如 "菜单A > 菜单A1 > 页面C"），
    后续所有步骤的导航列自动携带，直到下次变更。导航是单独一列，不是分支。
    同时记录一条轻量导航变更步骤（不截图），审计可见何时切页。"""
    state = load_state(session_id)
    crumbs = [c.strip() for c in nav_str.replace("＞", ">").split(">") if c.strip()]
    state["nav"] = crumbs
    state["nav_source"] = "explicit"
    save_state(session_id, state)
    append_step(session_id, "main", "nav", f"导航设置: {' > '.join(crumbs)}", "", nav=crumbs)
    print(f"SUCCESS: Page breadcrumbs set: {' > '.join(crumbs)}")
    return crumbs

AUTO_NAV_JS = r"""
() => {
    // 1. 优先探测标准面包屑组件（真实层级导航，可信）
    const sels = ['.el-breadcrumb', '.ant-breadcrumb', '.breadcrumb', '[class*="breadcrumb"]'];
    for (const s of sels) {
        const el = document.querySelector(s);
        if (!el) continue;
        const items = [...el.querySelectorAll('span, a, li')]
            .map(n => (n.innerText || '').replace(/\s+/g, '').trim())
            .filter(t => t && t !== '/' && t !== '>');
        const out = [];
        for (const t of items) { if (out[out.length-1] !== t) out.push(t); }
        if (out.length >= 2) return out;   // 面包屑至少两级才有层级语义
    }
    // 2. 内部状态 tab 过滤：列表页的状态筛选 tab（全部/待审核/已退回...）不是导航层级，
    //    特征是位于 el-tabs__header / el-radio-group / 同容器内多个同级 active 切换项
    const tabContainers = '.el-tabs__header, .el-radio-group, .el-segmented, [class*="status-tab"], [class*="filter-tab"]';
    // 3. 次选：高亮选中的导航菜单项（侧边/顶部菜单，须排除状态 tab 容器内的命中）
    const activeMenus = [...document.querySelectorAll('.active, .is-active, [aria-selected="true"]')]
        .filter(el => !el.closest(tabContainers));
    for (const el of activeMenus) {
        // 菜单项若含父级层级（如带 el-submenu 祖先），向上收集父菜单文本构成层级
        const chain = [];
        let cur = el;
        while (cur && cur !== document.body) {
            if (cur.classList && (cur.classList.contains('el-submenu') || cur.classList.contains('el-menu-item'))) {
                const tEl = cur.querySelector(':scope > .el-submenu__title span, :scope > span, :scope > a span, :scope > a');
                const t = (tEl ? tEl.innerText : cur.innerText || '').replace(/\s+/g, ' ').trim();
                if (t && t.length < 40) chain.unshift(t);
            }
            cur = cur.parentElement;
        }
        // 去重相邻重复（同一菜单名在父子链上重复出现时只保留一次）
        const out = [];
        for (const t of chain) { if (out[out.length-1] !== t) out.push(t); }
        if (out.length >= 1) return out;
    }
    // 没有真实层级导航时返回 null，由 resolve_nav 保留显式 nav 或当前状态。
    // 决不返回单元素结果冒充层级导航（内部状态 tab/单个高亮元素会被误判为导航）。
    return null;
}
"""

def auto_nav(page, session_id):
    """dump 时自动探测页面面包屑更新导航状态；探测不到则保留人工 nav 设置"""
    try:
        with open(get_session_meta_file(session_id), encoding="utf-8") as stream:
            prefixes = json.load(stream).get("prefixes", [])
        before = page.url
        if page.is_closed() or not url_allowed(before, prefixes):
            return None
        crumbs = page.evaluate(AUTO_NAV_JS)
        if page.is_closed() or page.url != before:
            return None
        if crumbs:
            state = load_state(session_id)
            # 显式 nav 是用户定义的层级契约（菜单A > 菜单B > 页面C），自动探测不得覆盖。
            if state.get("nav_source") == "explicit":
                return state.get("nav") or crumbs
            if state.get("nav") != crumbs or state.get("nav_source") != "auto":
                state["nav"] = crumbs
                state["nav_source"] = "auto"
                save_state(session_id, state)
            return crumbs
    except Exception:
        pass
    return None

def resolve_nav(page, session_id):
    """解析步骤导航：显式 nav 面包屑优先；没有显式 nav 时才采用页面真实面包屑/活动菜单。
    页面 title/path 不伪造为菜单层级，避免破坏“菜单A > 菜单B > 页面C > 弹窗D”契约。"""
    state = load_state(session_id)
    if state.get("nav_source") == "explicit" and state.get("nav"):
        return state["nav"]
    return auto_nav(page, session_id) or current_nav(session_id)

def current_nav(session_id):
    """获取当前导航面包屑列表（人工 nav 设置或 dump 自动探测）"""
    return load_state(session_id).get("nav") or []

