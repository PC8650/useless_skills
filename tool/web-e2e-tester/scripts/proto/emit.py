# -*- coding: utf-8 -*-
"""命令实现：emit（proto/ 产物编排：页面还原 HTML + 结构册 MD + 快照 JSON + 状态机 + 批注 + README）"""
import base64
import json, os, re, time
from .consts import STATEMENT
from .state import load_pstate, slug, dedup_events, build_coverage, write_coverage
from .render_html import _esc, _render_tree, _tokens_css
from .render_md import _render_md


def _archive_assets(snap, out_root, key):
    """资源存档：内联 data URI 解码落盘 assets/，并把快照中的 src 改写为相对路径。
    目的：避免 base64 正文污染结构册（MD）与还原 HTML（单行可达数百 KB）。
    外链 URL 仅记录不下载（原型模式不主动外联）。
    除 assets[] 外，还递归清洗 layout/texts 等处的 background-image 内联图。"""
    counter = [0]

    def _save_data_uri(src):
        """data URI → assets/ 文件，返回相对路径；失败返回 None。
        兼容裸 data URI 与 CSS 包装形式 url("data:...")（background-image 常见）。"""
        try:
            m = re.search(r"data:([^;,]+)?(;base64)?,(.*)$", src, re.S)
            if not m:
                return None
            mime = (m.group(1) or "application/octet-stream").strip()
            b64 = m.group(3).strip().rstrip('"\')').strip()
            ext = {"image/png": "png", "image/jpeg": "jpg", "image/jpg": "jpg",
                   "image/gif": "gif", "image/svg+xml": "svg", "image/webp": "webp"}.get(mime, "bin")
            fname = f"{key}_asset{counter[0]:02d}.{ext}"
            counter[0] += 1
            with open(os.path.join(out_root, "assets", fname), "wb") as fp:
                fp.write(base64.b64decode(b64))
            return f"../assets/{fname}", fname, len(b64)
        except Exception:
            return None

    for a in snap.get("assets") or []:
        src = a.get("src", "") or ""
        if not src.startswith("data:"):
            continue
        saved = _save_data_uri(src)
        if saved:
            a["src"], a["archived"], a["bytes"] = saved
        else:
            a["src"] = f"(内联资源解码失败，{len(src)} 字节)"

    # 递归清洗：任何字符串值中的 data URI（如 background-image）
    def scrub(node):
        if isinstance(node, dict):
            for k, v in list(node.items()):
                if isinstance(v, str) and "base64," in v and "data:" in v:
                    saved = _save_data_uri(v)
                    if saved:
                        node[k] = f"url({saved[0]})"
                else:
                    scrub(v)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                if isinstance(v, str) and "base64," in v and "data:" in v:
                    saved = _save_data_uri(v)
                    if saved:
                        node[i] = f"url({saved[0]})"
                else:
                    scrub(v)

    scrub(snap)
    return snap


def _viewport_note(st):
    """汇总各页采集视口，供 README 声明。列宽/横滚结论依赖视口宽度，必须显式告知。"""
    vps = []
    for pg in st.get("pages", []):
        sf = pg.get("snapshot_file")
        if not sf or not os.path.exists(sf):
            continue
        try:
            with open(sf, "r", encoding="utf-8") as fp:
                vp = (json.load(fp).get("meta") or {}).get("viewport")
            if vp:
                vps.append(f"{pg['name']} {vp[0]}×{vp[1]}")
        except Exception:
            pass
    return "；".join(vps) if vps else "未记录"


def cmd_emit(args):
    st = load_pstate(args.session)
    target_pages = getattr(args, "pages", None)
    coverage = build_coverage(st, target_pages)
    force_incomplete = bool(getattr(args, "force_incomplete", False))
    incomplete_reason = str(getattr(args, "incomplete_reason", "") or "").strip()
    if force_incomplete and not incomplete_reason:
        print("ERROR: --force-incomplete requires --incomplete-reason to identify accepted gaps")
        return
    if force_incomplete:
        acceptance = {"reason": incomplete_reason,
                      "blocking_reasons": list(coverage.get("blocking_reasons", [])),
                      "accepted_at": time.time(), "gate_ready_before_emit": coverage["ready_to_emit"]}
        st.setdefault("incomplete_acceptances", []).append(acceptance)
        from .state import save_pstate
        save_pstate(args.session, st)
        coverage["incomplete_acceptance"] = acceptance
        coverage["blocking_reasons"].append("用户已接受不完整草稿：" + incomplete_reason)
    if not coverage["ready_to_emit"] and not force_incomplete:
        print("ERROR: Coverage checks blocked emit. Run status or coverage and resolve or document the remaining items.")
        for reason in build_coverage(st, target_pages, console=True)["blocking_reasons"][:40]:
            print(f"  - {reason}")
        print("Use --force-incomplete only to generate an explicitly incomplete draft.")
        return
    # 事件去重（兼容旧会话）：旧会话可能已累积重复事件，emit 前统一折叠，
    # 保证状态机 / 结构册第 3 节 / README 覆盖度三处计数一致。
    st["events"], _folded = dedup_events(st.get("events", []))
    if _folded:
        print(f"NOTE: Collapsed {_folded} duplicate events with matching observations before emit.")
    # --out 语义 = 产物父目录：产物固定落在 <父目录>/proto/，保证产物目录名恒为 proto。
    # 兼容守卫：若 --out 以 proto 结尾（如缺省 ./proto 或显式传 ./proto），直接作为产物根，
    # 避免嵌套 proto/proto。proto.py / driver.py 透传 --out，此处是唯一语义点。
    out_arg = os.path.abspath(args.out or "./proto")
    out_root = out_arg if os.path.basename(out_arg) == "proto" else os.path.join(out_arg, "proto")
    os.makedirs(out_root, exist_ok=True)
    for sub in ("pages", "data", "annotations", "assets"):
        os.makedirs(os.path.join(out_root, sub), exist_ok=True)
    with open(os.path.join(out_root, "data", "coverage.json"), "w", encoding="utf-8") as fp:
        json.dump(coverage, fp, ensure_ascii=False, indent=2)
    emitted_flow_ids = {x.get("flow_id") for x in coverage.get("critical_flows", [])}
    critical_flows = [x for x in st.get("critical_flows", []) if x.get("flow_id") in emitted_flow_ids]
    with open(os.path.join(out_root, "data", "critical-flows.json"), "w", encoding="utf-8") as fp:
        json.dump({"flows": critical_flows}, fp, ensure_ascii=False, indent=2)
    project = args.project or "原型"
    emitted = []

    candidates = []
    for pg in st["pages"]:
        name = pg["name"]
        if target_pages and name not in target_pages:
            continue
        status = pg.get("scope_status") or "included"
        if status not in ("included", "jump_target"):
            continue
        # included 是本轮语义范围；jump_target 是从 included 页面跳转发现的目标，
        # 仍产出证据页，但必须显式标记为范围外跳转目标。
        candidates.append(pg)

    candidate_names = {pg["name"] for pg in candidates}
    scoped_events = [e for e in st.get("events", []) if e.get("page") in candidate_names]
    total_ev = len(scoped_events)
    if total_ev > 0:
        zero_event_pages = []
        for pg in candidates:
            p_events = [e for e in scoped_events if e.get("page") == pg["name"]]
            if not p_events and pg.get("snapshot_file") and os.path.exists(pg["snapshot_file"]):
                zero_event_pages.append(pg["name"])
        if zero_event_pages:
            print("WARN: These pages have snapshots but no assigned interaction events:", zero_event_pages)
            from collections import Counter
            dist = Counter(e.get("page") for e in st["events"])
            print("  Event counts by page:", dict(dist))
            print("  Use pages --add-current <name> to merge an automatically registered page.")

    for pg in candidates:
        sf = pg.get("snapshot_file")
        if not sf or not os.path.exists(sf):
            continue
        with open(sf, "r", encoding="utf-8") as fp:
            snap = json.load(fp)
        name = pg["name"]
        key = slug(name)
        snap = _archive_assets(snap, out_root, key)
        events = [e for e in st["events"] if e.get("page") == name]
        notes = [n for n in st["notes"] if n.get("page") == name]
        # ---- CSS 变量映射 ----
        css, varmap = _tokens_css(snap.get("tokens"))
        ctx = {"varmap": varmap, "tables": list(snap.get("tables") or []), "pagers": list(snap.get("paginations") or [])}
        # ---- 页面还原 HTML ----
        body_html = _render_tree(snap.get("layout"), ctx)
        branches = []
        for e in events:
            confirmation = e.get("confirmation_overlay")
            if confirmation:
                result = e.get("confirmation_result") or {}
                branches.append(
                    f'<template data-branch="confirm {e.get("ref", "")} [{_esc(result.get("text", ""))}] → result-state { _esc(e.get("confirmation_result_state_id") or e.get("state_id") or "unobserved") }">\n'
                    f'  <div class="proto-branch">【确认弹层取证】{_esc(confirmation.get("kind", "dialog"))}「{_esc(confirmation.get("title", ""))}」\n'
                    f'  提示：{_esc((confirmation.get("text") or "")[:1200])}\n'
                    f'  确认结果：{_esc(result.get("text", ""))} | 已点击：{bool(result.get("clicked"))}\n'
                    f'  结果态：{_esc(str(e.get("confirmation_result_state_id") or e.get("state_id") or "未观察到"))}</div>\n'
                    f'</template>'
                )
            if e.get("overlay"):
                o = e["overlay"]
                btns = " | ".join(b.get("text", "") for b in o.get("buttons", []))
                branches.append(
                    f'<template data-branch="tap {e["ref"]} [{e["action"]}] 「{_esc(e.get("target",""))}」 → {o["kind"]}「{_esc(o.get("title",""))}」'
                    f'{"（已自动关闭）" if e.get("revert") in ("auto-closed",) else ("（已确认提交）" if e.get("revert") == "confirmed" else "")}">\n'
                    f'  <div class="proto-branch">【分支浮层 {o["kind"]}】标题: {_esc(o.get("title",""))} | 宽: {_esc(o.get("width",""))} | 按钮: {_esc(btns)}\n'
                    f'  字段: {_esc("、".join(o.get("fieldLabels", []))[:300])}\n'
                    f'  内容:\n  {_esc((o.get("text","") or "")[:800])}</div>\n'
                    f"</template>"
                )
            if e.get("panel"):
                p = e["panel"]
                options = p.get("options") or []
                option_text = " | ".join(str(x.get("text", "")) for x in options[:20])
                branches.append(
                    f'<template data-branch="tap {e["ref"]} [{e["action"]}] 「{_esc(e.get("target",""))}」 → panel「{_esc(p.get("kind",""))}」">\n'
                    f'  <div class="proto-branch">【分支面板 {p.get("kind","")}】库提示: {_esc(p.get("lib",""))} | 选项数: {p.get("optionCount", len(options))} | 选项: {_esc(option_text)}\n'
                    f'  语义域: {_esc(",".join(e.get("semantic_domains", [])))}</div>\n'
                    f"</template>"
                )
            if e.get("route_changed"):
                branches.append(
                    f'<template data-branch="tap {e["ref"]} [{e["action"]}] 「{_esc(e.get("target",""))}」 → route「{_esc(e.get("route_page", e.get("url_after",""))) }」">\n'
                    f'  <div class="proto-branch">【路由分支】{_esc(e.get("url_before",""))} → {_esc(e.get("url_after",""))}\n'
                    f'  语义域: {_esc(",".join(e.get("semantic_domains", [])))}</div>\n'
                    f"</template>"
                )
            domains = [d for d in (e.get("semantic_domains") or []) if d not in ("route", "overlay", "panel", "feedback")]
            if domains and not e.get("overlay") and not e.get("panel") and not e.get("route_changed"):
                evidence = ", ".join(e.get("semantic_evidence") or [])
                branches.append(
                    f'<template data-branch="tap {e["ref"]} [{e["action"]}] 「{_esc(e.get("target",""))}」 → state「{_esc(",".join(domains))}」">\n'
                    f'  <div class="proto-branch">【状态分支】类别: {_esc(e.get("action_taken",""))} | 语义域: {_esc(",".join(domains))} | 证据: {_esc(evidence[:500])}</div>\n'
                    f"</template>"
                )
            if e.get("toasts"):
                branches.append(f'<template data-branch="tap {e["ref"]} [{e["action"]}] 「{_esc(e.get("target",""))}」 → toast">\n  <div class="proto-branch">【反馈】{_esc(json.dumps(e["toasts"], ensure_ascii=False))}</div>\n</template>')
        is_jump = pg.get("scope_status") == "jump_target"
        jump_source = pg.get("scope_source") or {}
        jump_evidence = jump_source.get("evidence") or {}
        jump_action = jump_evidence.get("target_text") or jump_evidence.get("href") or jump_source.get("ref") or "范围内页面交互"
        jump_from = jump_source.get("page") or "范围内页面"
        jump_note = ""
        if is_jump:
            jump_note = (f'<p class="proto-statement proto-jump-note">⚠️ 跳转目标页：本页来自「{_esc(jump_from)}」的「{_esc(jump_action)}」操作跳转；'
                         f'当前原型标题/目录未确认属于本轮语义范围。开发时需结合项目现状判断页面是否已存在或需要开发；未确认前应排除。</p>')

        page_html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{_esc(name)} · 原型结构还原（样式参考）</title>
<style>
{css}
</style>
</head>
<body>
<p class="proto-statement">{STATEMENT}</p>
{jump_note}
<p class="proto-statement">页面: {_esc(name)} | 路由: {_esc(pg.get("url",""))} | 快照时间: {time.strftime('%Y-%m-%d %H:%M', time.localtime(pg.get("scanned_at") or time.time()))}</p>
<p class="proto-statement">响应式断点: {json.dumps(snap.get("meta", {}).get("breakpoints"), ensure_ascii=False) if snap.get("meta", {}).get("breakpoints") else "未检出 @media 规则"}</p>
<!-- ═══ 默认态布局还原（内联样式为快照时的 computedStyle 白名单值；颜色/字号已映射为 :root CSS 变量） ═══ -->
<div id="proto-restore">
{body_html}
</div>
<!-- ═══ 交互分支区块（tap 全遍历捕获；template 内内容默认不渲染，供开发 LLM 读取） ═══ -->
{chr(10).join(branches)}
<!-- ═══ 机器友好数据契约：完整七层快照内嵌于此 ═══ -->
<script type="application/json" id="__PROTO_DATA__">{json.dumps(snap, ensure_ascii=False)}</script>
</body>
</html>"""
        with open(os.path.join(out_root, "pages", f"{key}.html"), "w", encoding="utf-8") as fp:
            fp.write(page_html)
        # ---- 快照 JSON ----
        with open(os.path.join(out_root, "data", f"{key}.snapshot.json"), "w", encoding="utf-8") as fp:
            json.dump(snap, fp, ensure_ascii=False, indent=1)
        # ---- MD 结构册 ----
        md = _render_md(name, pg, snap, events, notes, st)
        if is_jump:
            md = f"> ⚠️ **跳转目标页**：来自「{_esc(jump_from)}」的「{_esc(jump_action)}」操作跳转；当前原型标题/目录未确认属于本轮语义范围。开发时需结合项目现状判断页面是否已存在或需要开发；未确认前应排除。" + (chr(10) * 2) + md


        with open(os.path.join(out_root, "data", f"{key}.md"), "w", encoding="utf-8") as fp:
            fp.write(md)
        # ---- 批注 ----
        ann = [f"# {name} · 页面批注与排除说明\n",
               f"> 来源: 原型「页面批注」抽屉（原型说明文档，不属于页面布局样式范围）\n"]
        if is_jump:
            ann.append(f"> ⚠️ **跳转目标页**：来自「{_esc(jump_from)}」的「{_esc(jump_action)}」操作跳转；当前原型标题/目录未确认属于本轮语义范围。开发时需结合项目现状判断页面是否已存在或需要开发；未确认前应排除。\n")
        for n in notes:
            ann.append(f"## {n.get('title','批注')}\n\n{n.get('content','')}\n")
        exs = [x for x in snap.get("excluded", [])]
        ann.append(f"## 排除范围（本产物未纳入布局样式的区域）\n")
        if st.get("excludes"):
            for r in st["excludes"]:
                ann.append(f"- 规则 [{r['kind']}] `{r['rule']}`（来源: {r.get('source','')}）")
        if exs:
            ann.append(f"\n命中区域 {len(exs)} 处：")
            for x in exs[:20]:
                ann.append(f"- {x.get('text','')[:100]}")
        if not st.get("excludes") and not exs:
            ann.append("- （无）")
        with open(os.path.join(out_root, "annotations", f"{key}.md"), "w", encoding="utf-8") as fp:
            fp.write("\n".join(ann))
        emitted.append(name)
    # ---- 状态机 ----
    with open(os.path.join(out_root, "data", "state-machine.json"), "w", encoding="utf-8") as fp:
        json.dump({"statement": STATEMENT, "events": [e for e in st.get("events", []) if e.get("page") in set(emitted)]}, fp, ensure_ascii=False, indent=1)
    # ---- index.html ----
    emitted_pages = {p.get("name"): p for p in st["pages"] if p.get("name") in emitted}
    links = "\n".join(
        f'<li><a href="pages/{slug(name)}.html">{_esc(name)}</a> — {_esc((pg.get("url") or "")[:80])}{"【跳转目标】" if pg.get("scope_status") == "jump_target" else ""}</li>'
        for name, pg in emitted_pages.items()
    )
    idx = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>{_esc(project)} · 原型结构产物（样式参考）</title>
<style>body{{font-family:system-ui,"Microsoft YaHei",sans-serif;max-width:860px;margin:40px auto;padding:0 16px}}li{{margin:6px 0}}</style></head>
<body><h1>{_esc(project)} · 原型结构产物</h1>
<p class="proto-statement">{STATEMENT}</p>
<h2>页面清单（共 {len(emitted)} 页）</h2><ul>{links}</ul>
<h2>产物结构</h2><pre>pages/  语义还原 HTML（默认态 + data-branch 分支区块 + 内嵌快照 JSON）
data/   *.md 结构册（主读层） | *.snapshot.json（机器层） | state-machine.json | critical-flows.json
annotations/  页面批注全文 + 排除说明
assets/ 局部截图（仅非 DOM 渲染元素，如 canvas）</pre></body></html>"""
    with open(os.path.join(out_root, "index.html"), "w", encoding="utf-8") as fp:
        fp.write(idx)
    # ---- README ----
    completeness_notice = (f"⚠️ 本产物由 `--force-incomplete` 强制生成；接受缺口原因：{_esc(incomplete_reason)}；仍有未决项。不得视为全量覆盖。"
                           if force_incomplete else "✅ 覆盖门禁通过（当前纳入范围内无阻断项；不代表所有交互均已操作或验证）。")
    jump_target_names = [name for name in emitted if emitted_pages.get(name, {}).get("scope_status") == "jump_target"]
    jump_target_lines = "\n".join(
        f"- [{name}](pages/{slug(name)}.html) — 从「{_esc((emitted_pages[name].get('scope_source') or {}).get('page','范围内页面'))}」的「{_esc(((emitted_pages[name].get('scope_source') or {}).get('evidence') or {}).get('target_text') or ((emitted_pages[name].get('scope_source') or {}).get('evidence') or {}).get('href') or '页面交互')}」到达；是否纳入开发需按本轮需求确认。"
        for name in jump_target_names
    ) or "- 无。"
    blocking_reasons = coverage.get("blocking_reasons", [])
    blocking_summary = (f"- 当前有 {len(blocking_reasons)} 项未决或阻断事项；逐项任务与证据见 `data/coverage.json`。"
                        if blocking_reasons else "- 当前账本无阻断项；这不等于所有业务行为都已穷尽。")
    readme = f"""# {project} · 开发交接

> {STATEMENT}

> **覆盖状态**：{completeness_notice}

## 开发前提
- 本产物是页面结构、样式与可观察交互的参考，不是可直接复制的实现模板。按目标项目自身框架、组件库、路由、数据模型与编码规范实现。
- 快照中的表格行、状态、选项和表单值可能是原型 mock；只用来理解形态与状态变化，不当作真实业务数据或接口契约。
- 未在需求中确认的跳转目标不要自动列为开发范围；页面覆盖和探索限制见 `data/coverage.json`。

## 产物索引
- `data/<page>.md`：每页结构册，开发阅读入口，概括布局、组件、交互状态与样式 token。
- `pages/<page>.html`：可读的默认态还原；`<template data-branch="...">` 保存非默认分支，不会在页面中渲染。
- `data/state-machine.json`：实际观察到的动作、前后状态、弹层和分支结果。
- `data/<page>.snapshot.json`：页面完整结构与样式快照；HTML 内 `#__PROTO_DATA__` 是同一快照的内嵌副本。
- `annotations/<page>.md`：页面批注和排除说明。
- `data/critical-flows.json`：关键流程步骤、观察结果与证据引用。
- `data/coverage.json`：逐页、逐状态 refs、待办、未验证范围与门禁阻断原因。
- `index.html`：页面导航。

## 开发 LLM 阅读与实施步骤
1. **定范围、读目标项目**：对照用户需求确认本次页面和结果分支范围；先检查目标项目已有路由、页面、组件、设计 token、状态管理与接口契约。产物中出现的页面或按钮不是自动新增功能的依据。
2. **建立页面基线**：逐页阅读 `data/<page>.md`，整理默认态布局、组件层级、表单字段、表格列、分页/滚动形态、样式 token 与页面定位。
3. **逐页读完整快照并对照状态**：每个要实现的页面都打开对应 `data/<page>.snapshot.json`，沿 `layout` 树从根到叶阅读实际节点、嵌套关系和顺序；不要只凭结构册摘要推断页面。重点核对容易被摘要压缩的细节，例如状态圆点是否由多个节点组成、联系人是否同行/分行、检查项使用何种 tag、各板块的先后顺序，以及控件实际位于哪个容器。再按 state/ref 对照 `data/state-machine.json` 的触发动作、前态、结果态和可见变化；需要时查看完整 snapshot 中对应状态的控件与样式。`pages/<page>.html` 的隐藏 `<template data-branch>` 是阅读用的分支摘要，不是运行时代码；不同状态中的相同 ref 仍代表不同状态证据。
4. **区分事实与缺口**：用 `annotations/` 和 `data/critical-flows.json` 理解已确认口径；把每项信息标为已观察、需求预期、mock 样例或未验证。用 `data/coverage.json` 查 pending/unreachable/truncated 项；缺少观察不等于功能不存在。材料冲突时以确认过的需求和目标项目契约为准，并列出需要澄清的差异。
5. **按需查阅用户提供的原型文件**：对尚未探索或证据不足的分支，若用户提供了可读的原型文件（如 HTML、组件源码或交互实现），结合当前开发任务查找对应触发条件、状态转移和结果表现，用来补充理解。将文件推断与浏览器实测分开标注；静态文件线索不等同运行时验证，也不据此扩大本轮需求范围。
6. **形成实现映射后再编码**：先列出“原型页面/状态 → 目标路由/组件”“原型动作/结果 → 目标交互/状态更新”“原型 token → 目标设计 token”“原型字段 → 目标数据契约”的映射；复用目标项目组件与接口，不复制原型框架类名，不把 mock 值写成业务常量。
7. **按切片实现并验证**：完成需求、结构册、完整 snapshot 与状态机的阅读后，先实现一个页面默认态，再逐个实现有证据支持的交互分支；以对应 state/ref 和结果态验证布局、状态转换与反馈。未验证分支保留为明确缺口，不得声称已实现或已穷尽。

## 未确认范围
{jump_target_lines}

## 覆盖与限制
{blocking_summary}
- README 中的门禁状态仅表示当前账本是否有阻断项，不证明所有交互或服务端行为已穷尽。
- 当前采集视口：{_viewport_note(st)}。响应式只枚举断点，未逐档渲染；动效、不可观察的服务端副作用和未展开的懒加载内容不一定在快照中。
- Frontier 需要人工逐项复核；工具不会记录或证明复核已完成。
- 强制不完整产物的接受原因与缺口必须保留；不得把它描述为完整交付。
"""
    with open(os.path.join(out_root, "README.md"), "w", encoding="utf-8") as fp:
        fp.write(readme)
    print(f"SUCCESS: Generated proto/ artifacts at {out_root}")
    for n in emitted:
        print(f"  - Page [{n}]: pages/{slug(n)}.html + data/{slug(n)}.md + annotations/{slug(n)}.md")
    print(f"  - data/state-machine.json ({sum(1 for e in st.get('events', []) if e.get('page') in set(emitted))} events for emitted pages) + README.md + index.html")
    print("These artifacts are style references. Review visually complex pages before relying on them.")
