# -*- coding: utf-8 -*-
"""MD 结构册渲染器（紧凑语义层——面向 LLM 低负担阅读；全量细节在 snapshot.json 机器层）"""
import json
from .consts import STATEMENT


def _asset_brief(a):
    """资源摘要：内联 data URI 只报类型/尺寸/字节数，绝不把 base64 正文写进结构册
    （否则单行可达数百 KB，彻底破坏主读层可读性）；外链 URL 原样保留。"""
    src = a.get("src", "") or ""
    if src.startswith("data:"):
        mime = src.split(";", 1)[0].replace("data:", "") or "data"
        return f"内联 {mime}（{len(src)} 字节，已存档 assets/）"
    return src


def _frz(v):
    return {"left": "[冻左]", "right": "[冻右]"}.get(v, f"[冻{v}]" if v else "")




def _render_md(name, pg, snap, events, notes, st):
    L = []
    L.append(f"# {name} · 结构册\n")
    L.append(f"> {STATEMENT}\n")
    meta = snap.get("meta", {})
    bps = meta.get("breakpoints")
    vp = meta.get("viewport")
    head = [f"路由 `{pg.get('url', '')}`", f"标题 {meta.get('title', '')}"]
    if vp:
        # 采集视口必须显式标注：列宽/横滚/换行等结论均依赖该宽度，
        # 不同视口下同一页可能从「无横滚」变为「有横滚」，不标注会误导下游。
        head.append(f"采集视口 {vp[0]}×{vp[1]}")
    if snap.get("breadcrumb"):
        head.append(f"面包屑 {snap['breadcrumb']}")
    if bps:
        head.append(f"断点 {json.dumps(bps, ensure_ascii=False)}")
    L.append("- " + " | ".join(head))
    cons = snap.get("containers", [])
    stk = snap.get("stickies", [])
    if cons or stk:
        hx = sum(1 for c in cons if c.get("scrollableX"))
        L.append(f"- 可滚动容器 {len(cons)} 个（横向 {hx}）｜ 冻结/吸附 {len(stk)} 个（逐容器详情见 snapshot.json）")
    L.append("")

    # ---- 1. 布局骨架（容器级缩进树：容器/文本/伪元素/关键样式/布局语义一体） ----
    L.append("## 1. 布局骨架\n")
    # 布局语义默认值：过滤后只保留有信息量的值（对齐/换行/间距/列宽）
    LAYOUT_DEFAULTS = {"", "block", "row", "normal", "start", "nowrap", "auto", "0px", "none", "visible", "left", "stretch"}
    def walk(n, d, out, parent_display=None):
        # 深度上限 14：业务容器（卡片头/统计行/表单/表格）实测在 9~12 层，
        # 过浅会把骨架截断成空壳（只剩 el-card__body 而看不到内部组件）
        if n is None or d > 14:
            return
        # 图标雪碧图（svg/symbol/path）是纯噪声：无文本、无布局语义，整枝跳过
        if n.get("t") in ("svg", "symbol", "path", "use", "defs", "g"):
            return
        label = n.get("t", "div") + (("." + n["c"].split(" ")[0]) if n.get("c") else "")
        x = (n.get("x") or "")[:36]
        s = n.get("s") or {}
        key = []
        if s.get("display") not in (None, "", "block"):
            key.append(f"display={s['display']}")
        # 布局语义：对齐/换行/间距/文字对齐（默认值已过滤，避免噪音）
        for k in ("flex-direction", "justify-content", "align-items", "flex-wrap", "gap", "margin", "text-align"):
            v = s.get(k)
            if v and v not in LAYOUT_DEFAULTS:
                key.append(f"{k}={v}")
        # 列宽分配：flex 子元素的 computed width 即实际占位宽度（父为 flex 时才输出，避免全树 width 噪音）
        if parent_display == "flex" and s.get("width") and s.get("width") != "auto":
            key.append(f"width={s['width']}")
        if s.get("padding") not in (None, "", "0px"):
            key.append(f"padding={s['padding']}")
        if s.get("background-color") and s["background-color"] != "rgba(0, 0, 0, 0)":
            key.append(f"bg={s['background-color']}")
        ps = ""
        if n.get("pb"):
            ps += f" [::before「{n['pb']}」]"
        if n.get("pa"):
            ps += f" [::after「{n['pa']}」]"
        out.append("  " * d + f"- `{label}` {'(' + ';'.join(key) + ')' if key else ''} {('「' + x + '」') if x else ''}{ps}")
        for c in n.get("ch", []) or []:
            walk(c, d + 1, out, s.get("display"))
    walk(snap.get("layout"), 0, L)
    if not snap.get("layout"):
        L.append("- （布局树为空，见 snapshot.json）")
    L.append("")

    # ---- 2. 组件清单（表单/表格/分页器，全部单行紧凑） ----
    L.append("## 2. 组件清单\n")
    form_count = len(snap.get("forms", []))
    table_count = len(snap.get("tables", []))
    pagination_count = len(snap.get("paginations", []))
    overlay_count = len(snap.get("overlays", []))
    L.append(f"- 当前快照采集：表单控件/组 {form_count} 项；表格 {table_count} 个；未分类控件簇 {pagination_count} 个；当前可见浮层 {overlay_count} 个。各数为本次 scan 快照记录数，不代表业务全集。\n")
    if snap.get("forms"): 
        panel_by_ref = {}
        for e in events:
            if e.get("panel") and e.get("ref"):
                panel_by_ref[e["ref"]] = e["panel"]
        L.append("### 2.1 表单/查询区\n")
        for f in snap.get("forms", []):
            opts = " / ".join(o["text"] + ("☑" if o.get("checked") else "") for o in f.get("options", []))
            line = (f"- **{f.get('label','') or '(未命名)'}**[{f.get('type')}]"
                    + (f"值=`{f.get('value','')}`" if f.get("value") else "")
                    + (f"占位=`{f.get('placeholder','')}`" if f.get("placeholder") else "")
                    + (f" 选项: {opts}" if opts else "")
                    + (f" ref=`{f['ref']}`" if f.get("ref") else "")
                    + (" 必填" if f.get("required") else "") + (" [禁用]" if f.get("disabled") else ""))
            L.append(line)
            pn = panel_by_ref.get(f.get("ref"))
            if pn:
                flags = []
                if pn.get("empty"):
                    flags.append(f"空面板(空态:{pn.get('emptyText','')})")
                if pn.get("multi"):
                    flags.append("多选")
                if pn.get("singleSelected"):
                    flags.append("单选")
                if pn.get("cascaderMenus"):
                    flags.append(f"级联{pn['cascaderMenus']}列")
                if pn.get("searchable"):
                    flags.append("可搜索")
                if pn.get("scrollable"):
                    flags.append("滚动")
                if pn.get("hasPagination"):
                    flags.append("翻页")
                lib = pn.get("lib", "unknown")
                lib_tag = "" if lib == "unknown" else f"|{lib}"
                L.append(f"  - 面板[{pn.get('kind','')}{lib_tag}] "
                         + ("、".join(flags) or "标准单选")
                         + f" 宽{pn.get('width','')}"
                         + (f" 选中色={pn.get('selectedStyle',{}).get('color','')}" if pn.get("selectedStyle") else "")
                         + ("（未知库·结构推断）" if lib == "unknown" else ""))
                if pn.get("options"):
                    L.append("  - 样本(mock 预设): "
                             + " / ".join(("☑" if o.get("checked") else "") + ("⛔" if o.get("disabled") else "") + o.get("text", "") for o in pn["options"]))
        L.append("")
    for t in snap.get("tables", []):
        sx = t.get("scrollX") or {}
        lib = t.get("lib", "unknown")
        lib_tag = f"/{lib}" if lib != "unknown" else ""
        owner = t.get("owner", "")
        owner_tag = f" [浮层:{owner}]" if owner and owner != "main" else ""
        L.append(f"### 2.2 表格（当前 DOM 可见 {t.get('rowCount','?')} 行 × {len(t.get('columns',[]))} 列"
                 + ("，勾选列" if t.get("checkboxColumn") else "")
                 + (f"，横向滚动: 可({sx.get('scrollWidth')}/{sx.get('clientWidth')})" if sx.get("enabled") else "，无横滚")
                 + f"）[{t.get('kind','table')}{lib_tag}]{owner_tag}\n")
        # 浮层内表格的可见性提示：机械采集只采到 scan 时刻可见的浮层表格；
        # 其余浮层表格需 LLM 按状态机逐个触发后补采。
        if owner_tag:
            L.append("- ⚠ 此表位于浮层内，仅采到 scan 时刻可见态；其余浮层态需 LLM 触发后补采")
        # 列形态单行式：列名(宽)[冻结] cellType=… 枚举样式=… 动作=…
        # 行值不采集（mock 不作数，由接口提供），列形态即开发所需的全部信息。
        for c in t.get("columns", []):
            sh = c.get("shape") or {}
            parts = [c.get("title", "") + (f"({c.get('width','')})" if c.get("width") else "") + _frz(c.get("frozen"))]
            ct = sh.get("cellType", "unknown")
            parts.append(f"cellType={ct}")
            if sh.get("enumStyles"):
                parts.append("枚举样式=" + "/".join(sh["enumStyles"]))
            if sh.get("actions"):
                parts.append("动作=" + "/".join(sh["actions"]))
            L.append("- " + " ｜ ".join(parts))
        if t.get("rowCount", 0) == 0:
            L.append("- （空表格：0 行，列形态无法从行值推断，cellType 以 unknown 兜底，开发靠需求裁定）")
        L.append("")
    for p in snap.get("paginations", []):
        L.append("### 2.3 未验证控件簇\n")
        L.append(f"- 方向: {p.get('axis','unknown')} ｜ 控件数: {p.get('count',0)} ｜ refs: {p.get('controlRefs',[])} ｜ "
                 f"分类: {p.get('classification','unknown')} ｜ 证据: {', '.join(p.get('evidence',[]))}")
        L.append("- 簇形状不证明其为分页/筛选；需记录单项操作前后状态差分，证据不足时保留 unknown。\n")
    if not snap.get("forms") and not snap.get("tables") and not snap.get("paginations"):
        L.append("（本页未发现可记录的表单/表格/控件簇）\n")

    # ---- 3. 交互语义与覆盖度 ----
    L.append("## 3. 交互语义（tap 实测）\n")
    all_refs = list(dict.fromkeys(i.get("ref") for i in snap.get("interactive", []) if i.get("ref")))
    current_state = (st or {}).get("states", {}).get((pg or {}).get("current_state_id"), {})
    current_unreachable = {x.get("ref") for x in current_state.get("unreachable_refs", []) if isinstance(x, dict) and x.get("ref")}
    current_pending = set(current_state.get("uncovered_refs", []))
    operated_refs, changed_refs = set(), set()
    for e in events:
        r0 = e.get("ref")
        if not r0:
            continue
        operated_refs.add(r0)
        has_change = bool(e.get("outcome") == "changed" or e.get("action_taken") not in (None, "", "none")
                          or e.get("semantic_domains") or e.get("overlay") or e.get("panel")
                          or e.get("toasts") or e.get("route_changed") or e.get("zones_changed") or e.get("hover_style"))
        if has_change:
            changed_refs.add(r0)
    current_refs = set(all_refs)
    operated_current = current_refs & operated_refs
    changed_current = current_refs & changed_refs
    pending_current = current_refs & current_pending
    unreachable_current = current_refs & current_unreachable
    if all_refs:
        L.append(f"- 当前快照交互 ref：{len(all_refs)} 个；有操作记录 {len(operated_current)} 个；有变化证据 {len(changed_current)} 个；待处理 {len(pending_current)} 个；标记不可达 {len(unreachable_current)} 个。"
                 "操作记录/变化证据按 ref 去重并与当前快照 ref 取交集；历史状态 ref 不计入此处。")
        untouched = [r0 for r0 in all_refs if r0 not in operated_refs and r0 not in current_unreachable]
        L.append("- 未操作且未标记不可达（行为未经验证）: "
                 + (", ".join(f"`{r}`" for r in untouched[:15]) + ("…" if len(untouched) > 15 else "") if untouched else "无"))
    if events:
        unique_event_refs = {e.get("ref") for e in events if e.get("ref")}
        changed_event_refs = {e.get("ref") for e in events if e.get("ref") and (
            e.get("outcome") == "changed" or e.get("action_taken") not in (None, "", "none")
            or e.get("semantic_domains") or e.get("overlay") or e.get("confirmation_overlay")
            or e.get("confirmation_result") or e.get("panel") or e.get("toasts")
            or e.get("route_changed") or e.get("zones_changed") or e.get("hover_style"))}
        L.append(f"- 本页状态机事件 {len(events)} 条（{len(unique_event_refs)} 个不同 ref；其中 {len(changed_event_refs)} 个 ref 有变化证据）。事件只计入本页且经过 emit 去重的记录。")
        L.append("")
        L.append("| 触发 | 结果 |")
        L.append("|---|---|")
        for e in events:
            res = []
            if e.get("route_changed"):
                tgt = e.get("route_page")
                if not tgt:
                    u = e.get("url_after", "")
                    for pg in (st or {}).get("pages", []):
                        if pg.get("url") and u.startswith(pg["url"].rstrip("/")):
                            tgt = pg["name"]
                            break
                res.append("路由→" + (f"[{tgt}]" if tgt else e.get("url_after", "")[:40]))
            if e.get("confirmation_overlay"):
                c = e["confirmation_overlay"]
                cr = e.get("confirmation_result") or {}
                res.append(f"确认分支：{c.get('kind', 'dialog')}「{c.get('title', '')}」提示={ (c.get('text') or '')[:120] }；点击={cr.get('text', '')}；结果态={e.get('confirmation_result_state_id') or e.get('state_id') or '未观察到'}")
            if e.get("overlay"):
                o = e["overlay"]
                btns = "/".join(b.get("text", "") for b in o.get("buttons", [])[:3])
                # fieldLabels 为空时回退到 rows 计数，但语义是「浮层行数」而非「表单字段数」，
                # 标签必须随之切换，否则 message-box 会被误读为含 4 个表单字段。
                if o.get("fieldLabels"):
                    nf = f"字段:{len(o['fieldLabels'])}个"
                elif o.get("rows"):
                    nf = f"行:{len(o['rows'])}行"
                else:
                    nf = ""
                res.append(f"{o['kind']}「{o.get('title','')}」{o.get('width','')} 按钮:{btns} {nf}（布局明细见 state-machine.json）")
            if e.get("panel"):
                pn2 = e["panel"]
                res.append(f"面板[{pn2.get('kind','')}]"
                           + ("空" if pn2.get("empty") else f"{pn2.get('optionCount','?')}项")
                           + ("/多选" if pn2.get("multi") else "")
                           + (f"/级联{pn2.get('cascaderMenus')}列" if pn2.get("cascaderMenus") else ""))
            if e.get("hover_style"):
                res.append(f"hover: color={e['hover_style'].get('color','')} bg={e['hover_style'].get('background-color','')}")
            if e.get("toasts"):
                res.append("Toast: " + "、".join(e["toasts"][:2]))
            if e.get("apis"):
                res.append("接口: " + "、".join(e["apis"][:2]))
            if e.get("zones_changed"):
                res.append("区域变化: " + ",".join(e["zones_changed"].keys()))
            if e.get("action_taken") not in (None, "", "none"):
                res.append("观察分类: " + str(e.get("action_taken")))
            if e.get("semantic_domains"):
                res.append("变化域: " + ",".join(str(x) for x in e["semantic_domains"]))
            if e.get("outcome"):
                res.append("结果: " + ("观察到变化" if e["outcome"] == "changed" else "未观察到变化" if e["outcome"] == "no-change" else str(e["outcome"])))
            act = e.get("action", "")
            if e.get("action") == "fill":
                act += f"({e.get('text','')})"
            rev = {"auto-closed": "已还原", "confirmed": "已确认"}.get(e.get("revert"), e.get("revert") or "")
            L.append(f"| {e.get('ref','')}「{e.get('target','')}」{act} | {'；'.join(res) or '(无可见变化)'}{('｜' + rev) if rev else ''} |")
    elif not all_refs:
        L.append("- （本页无可交互元素）")
    L.append("")

    # ---- 4. 样式 token ----
    L.append("## 4. 样式 token（频次 Top）\n")
    tk = snap.get("tokens", {})
    for k in ("colors", "fontSizes", "radii", "gaps"):
        items = sorted(tk.get(k, {}).items(), key=lambda kv: -kv[1])[:8]
        if items:
            L.append(f"- {k}: " + ", ".join(f"`{v}`×{c}" for v, c in items))
    L.append("")

    # ---- 5. 图标与资源 ----
    L.append("## 5. 图标与资源\n")
    ics = snap.get("icons", [])
    if ics:
        L.append("- 图标类名: " + ", ".join(f"`{i}`" for i in ics[:20]))
    for a in snap.get("assets", []):
        L.append(f"- 资源[{a.get('kind','img')}] {_asset_brief(a)}（{a.get('w','?')}px，URL 存档非截图）")
    if snap.get("nonDom"):
        L.append(f"- 非 DOM 渲染（允许 crop 截图）: {json.dumps(snap['nonDom'], ensure_ascii=False)}")
    if not ics and not snap.get("assets") and not snap.get("nonDom"):
        L.append("- （无）")
    L.append("")

    # ---- 6. 排除说明与批注指引 ----
    L.append("## 6. 排除说明与批注指引\n")
    ex_rules = (st or {}).get("excludes", [])
    for r in ex_rules:
        L.append(f"- 排除规则 [{r.get('kind','')}] `{r.get('rule','')}`（{r.get('source','')}）——命中元素已整体摘除、下方自动补位")
    hits = snap.get("excluded", [])
    if hits:
        L.append(f"- 本页命中 {len(hits)} 处（以下最多展示 8 处）:")
        for x in hits[:8]:
            # 排除摘要只取首行并压平空白，避免多行文本把结构册撑成巨块
            brief = " ".join(str(x.get("text", "")).split())[:60]
            L.append(f"  - [{x.get('rule','')}] {brief}")
    if notes:
        # 批注条数按「本页实际收录的批注」计，而非全局 notes 数（否则多页时每页都显示总数）
        L.append(f"- 页面批注全文见 `annotations/`（本页 {len(notes)} 条）——原型需求说明，非布局样式")
    if not ex_rules and not hits and not notes:
        L.append("- （无）")
    return "\n".join(L) + "\n"
