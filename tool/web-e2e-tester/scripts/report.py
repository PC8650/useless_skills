# -*- coding: utf-8 -*-
"""
scripts/report.py
Web E2E 测试报告生成器：
读取 driver.py 记录的步骤 JSONL，生成仿 VirusTotal Behavior 标签页交互式 HTML 报告：
- 顶部深蓝 Topbar + 关键指标概览卡片 (Overview)
- 左侧 Sticky 导航栏 (带分类数量徽标 Badge + Scrollspy 联动高亮)
- 右侧 VT 经典卡片流 (可单独折叠/展开 + 数量徽章)
  1. 测试目标与预期 (Goals & Results)
  2. 树形链路图 (Execution Tree - 目标层级树)
  3. 步骤明细审计流水 (Audit Timeline - 完整线性流水，支持搜索+操作类型过滤)
  4. 网络通讯 (Network Communications - 集中汇总会话全部 HTTP 请求)
  5. 缺陷清单 (Bug Tracker)
  6. 经验知识沉淀 (Sedimented Wiki Cards)
  7. 测试附件 (Attachments)
- 接口弹窗 (查看 curl / 请求头 / Query / Body / 响应头 / 响应体)
- 机器友好结构数据 (<script id="__REPORT_DATA__" type="application/json">)
- 证据截图 & 清单复制到 report/res/，交付物不纳入 cleanup 清理范围
"""
import argparse
import json
import os
from urllib.parse import urlparse
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import enc_boot  # 字符编码兼容引导（导入即生效）
from dcore.audit import build_audit
from dcore.downloads import resolve_download

SESSION_BASE_DIR = os.path.join(tempfile.gettempdir(), "agent_web_e2e_sessions")


def load_steps(session_id):
    """读取步骤 JSONL，返回有序记录列表"""
    steps_file = os.path.join(SESSION_BASE_DIR, f"{session_id}.steps.jsonl")
    if not os.path.exists(steps_file):
        raise FileNotFoundError(f"Step records not found: {steps_file}. Run init and record steps first.")
    records = []
    with open(steps_file, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    records.sort(key=lambda r: r.get("seq", 0))
    return records


def load_meta(session_id):
    meta_file = os.path.join(SESSION_BASE_DIR, f"{session_id}.json")
    if os.path.exists(meta_file):
        with open(meta_file, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def load_goals(session_id):
    """读取测试目标与预期记录，不存在则返回空列表"""
    goals_file = os.path.join(SESSION_BASE_DIR, f"{session_id}.goals.json")
    if os.path.exists(goals_file):
        try:
            with open(goals_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []


def load_wiki_sediments(session_id):
    """读取本次测试沉淀的经验记录（wiki 写入时同步记录到 session 临时目录）"""
    sed_file = os.path.join(SESSION_BASE_DIR, f"{session_id}.wiki.json")
    if os.path.exists(sed_file):
        try:
            with open(sed_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []


def collect_attachments(attach_paths, attach_dir):
    """将测试附件源文件复制到 report/attach/，返回附件清单 [{name, size}]。"""
    os.makedirs(attach_dir, exist_ok=True)
    manifest = []
    for src in attach_paths or []:
        if os.path.isdir(src):
            for root, _, files in os.walk(src):
                for fn in files:
                    full = os.path.join(root, fn)
                    rel = os.path.relpath(full, src)
                    dest = os.path.join(attach_dir, rel)
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    shutil.copy2(full, dest)
                    manifest.append({"name": rel, "size": os.path.getsize(dest)})
        elif os.path.isfile(src):
            dest = os.path.join(attach_dir, os.path.basename(src))
            shutil.copy2(src, dest)
            manifest.append({"name": os.path.basename(src), "size": os.path.getsize(dest)})
        else:
            print(f"WARN: Skipping missing attachment source: {src}")
    return manifest


def build_tree(records, goals=None):
    """构建「测试目标层级树」。"""
    goals = goals or []
    nodes = {
        "__root__": {"kind": "root", "label": "会话准备（目标外操作）", "children": [], "top_children": [], "steps": []}
    }

    for g in goals:
        nodes[f"goal_{g['id']}"] = {
            "kind": "goal", "gid": g["id"], "label": f"#{g['id']} {g.get('title') or ''}",
            "goal": g, "children": [], "steps": [],
        }

    for g in goals:
        key = f"goal_{g['id']}"
        pg = g.get("parent_gid")
        if pg and f"goal_{pg}" in nodes:
            nodes[f"goal_{pg}"]["children"].append(key)
        else:
            nodes["__root__"]["top_children"].append(key)

    for rec in records:
        action = rec.get("action", "")
        gid = rec.get("gid")
        if action == "goal" or action == "shot":
            continue
        key = f"goal_{gid}" if (gid and f"goal_{gid}" in nodes) else "__root__"
        nodes[key]["steps"].append(rec)

    from collections import Counter
    detail_counts = Counter((r.get("gid"), r.get("action"), r.get("detail", "")) for r in records)
    for node in nodes.values():
        for rec in node["steps"]:
            fork = []
            transition = rec.get("navigation")
            if transition == "new_tab":
                fork.append("tab")
            elif transition == "url_change":
                fork.append("jump")
            detail = rec.get("detail", "")
            if detail and detail_counts[(rec.get("gid"), rec.get("action"), detail)] > 2:
                fork.append("retry")
            rec["fork_type"] = fork
    return nodes


def _fork_label(t):
    return {
        "branch": "分支",
        "jump": "跳转",
        "tab": "Tab",
        "dialog": "弹窗",
        "retry": "重复记录",
    }.get(t, t)


def action_label(action):
    labels = {
        "init": "初始化",
        "act:click": "点击",
        "act:fill": "输入",
        "js": "执行JS",
        "dump": "提取元素",
        "check_style": "样式检查",
        "shot": "证据截图",
        "api": "接口调用",
        "goal": "登记目标",
        "verify": "校验目标",
        "nav": "导航设置",
        "dump_text": "元素清单存档",
        "note": "备注",
    }
    return labels.get(action, action)


def html_escape(s):
    if s is None:
        return ""
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def _readiness_label(status):
    return {"ready": "就绪取证", "timeout": "等待超时 · 仅供现场诊断",
            "unknown": "就绪未确认 · 仅供现场诊断", "target_missing": "未确认目标可见 · 仅供现场诊断",
            "capture_failed": "截图失败", "page_unavailable": "页面不可用或超出受信范围",
            "skipped_unchanged": "页面无变化 · 跳过截图", "not_checked": "未检查就绪"}.get(status, "就绪未确认")


def _bug_severity(goal):
    """从目标实际结果中提取约定级别；未标注时保持 unknown。"""
    text = str(goal.get("actual") or "")
    import re
    match = re.search(r"\b(P[0-3])\b", text, re.IGNORECASE)
    if match:
        return match.group(1).upper()
    if "Blocker" in text or "阻塞" in text:
        return "Blocker"
    return "unknown"


def _bug_kind(goal):
    text = str(goal.get("actual") or "")
    if "Blocker" in text or "环境数据缺失" in text or "环境阻塞" in text:
        return "blocker"
    return "bug"


def _record_apis(record):
    """读取新旧两种接口字段，统一附带来源步骤和分类。"""
    result = []
    direct = record.get("apis_direct") or []
    indirect = record.get("apis_indirect") or []
    if direct or indirect:
        for kind, items in (("direct", direct), ("indirect", indirect)):
            for item in items:
                api = dict(item)
                api["_kind"] = kind
                result.append(api)
    else:
        for item in record.get("apis") or []:
            api = dict(item)
            api["_kind"] = api.get("_kind") or "indirect"
            result.append(api)
    return result


def _compact_api(api, seq):
    """保留开发定位所需的请求/响应信息，避免复制无关报告字段。"""
    return {
        "step_seq": seq,
        "kind": api.get("_kind", "indirect"),
        "method": api.get("method", ""),
        "url": api.get("url", ""),
        "status": api.get("status"),
        "request": api.get("params", ""),
        "response": api.get("response", ""),
        "request_headers": api.get("req_headers") or {},
        "response_headers": api.get("resp_headers") or {},
        "request_body_file": api.get("req_body_file"),
        "response_body_file": api.get("api_body_file"),
        "duration_ms": api.get("duration_ms"),
    }


def _api_key(api):
    """用稳定字段去重同一接口在多个采集窗口中的重复记录。"""
    return json.dumps(
        [api.get("method"), api.get("url"), api.get("status"),
         api.get("request"), api.get("response")],
        ensure_ascii=False, sort_keys=True, default=str,
    )


def build_bug_report(session_id, meta, records, goals, audit=None):
    """Construct developer triage data; join full evidence through stable step IDs."""
    audit = audit or build_audit(session_id, records, goals)
    ordered = audit["steps"]
    failed_goals = [g for g in (goals or []) if g.get("status") == "fail" or g.get("bug")]
    bugs = []

    for goal in failed_goals:
        gid = goal.get("id")
        goal_seq = next((r.get("seq") for r in ordered
                         if r.get("action") == "goal" and r.get("gid") == gid), None)
        verify_records = [r for r in ordered
                          if r.get("action") == "verify" and r.get("gid") == gid]
        last_verify = verify_records[-1] if verify_records else None
        verify_seq = last_verify.get("seq") if last_verify else None

        related = []
        for record in ordered:
            if record.get("gid") != gid:
                continue
            seq = record.get("seq", 0)
            if goal_seq is not None and seq < goal_seq:
                continue
            if verify_seq is not None and seq > verify_seq:
                continue
            if record.get("action") in ("goal", "shot"):
                continue
            related.append(record)

        api_items = []
        reproduction_steps = []
        evidence = []
        for record in related:
            seq = record.get("seq")
            step = {
                "seq": seq,
                "action": record.get("action", ""),
                "purpose": record.get("purpose", ""),
                "detail": record.get("detail", ""),
                "url": record.get("url", ""), "page": record["page"],
                "target_element": record.get("target_element"),
                "downloads": record.get("downloads", []),
            }
            for field in ("toast", "pending_api", "shot_readiness", "action_outcome"):
                if record.get(field):
                    step[field] = record.get(field)
            reproduction_steps.append(step)

            for field in ("shot", "dump_text", "toast_shot"):
                if record.get(field):
                    evidence.append({"step_seq": seq, "type": field, "file": record.get(field)})

            for api in _record_apis(record):
                api_items.append(_compact_api(api, seq))

        actual = goal.get("actual") or (last_verify or {}).get("detail", "")
        bugs.append({
            "bug_id": f"BUG-{gid}",
            "gid": gid,
            "kind": _bug_kind(goal),
            "severity": _bug_severity(goal),
            "title": goal.get("title", ""),
            "page": goal.get("url") or (last_verify or {}).get("url", ""),
            "expected": goal.get("expected", ""),
            "actual": actual,
            "root_cause_hint": "未确认；请用证据验证根因，不要把实际结果当作根因。",
            "fix_direction": "根据 actual、request/response 和复现步骤定位并修复；修复后按 reproduction.steps 回归。",
            "verification": {
                "status": "fail",
                "verify_seq": verify_seq,
                "verify_detail": (last_verify or {}).get("detail", ""),
                "verify_actual": actual,
                "shot_readiness": (last_verify or {}).get("shot_readiness"),
            },
            "reproduction": {
                "step_seqs": [step["seq"] for step in reproduction_steps],
                "steps": reproduction_steps,
                "evidence": evidence,
            },
            "apis": api_items,
        })

    return {
        "schema_version": "1.0",
        "artifact_type": "web_e2e_bug_report",
        "session_id": session_id,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "summary": {
            "bug_count": sum(1 for b in bugs if b["kind"] == "bug"),
            "blocker_count": sum(1 for b in bugs if b["kind"] == "blocker"),
            "total_count": len(bugs),
        },
        "meta": {
            "browser": meta.get("browser_exe") or meta.get("browser_path"),
            "prefixes": meta.get("prefixes", []),
            "start_url": meta.get("start_url", ""),
        },
        "bugs": bugs,
    }


def write_bug_artifacts(report_root, bug_report):
    """写出供开发 LLM 直接读取的 JSON + 精简 Markdown。"""
    llm_dir = os.path.join(report_root, "llm")
    os.makedirs(llm_dir, exist_ok=True)

    json_path = os.path.join(llm_dir, "bug_report.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(bug_report, f, ensure_ascii=False, indent=2)

    md_path = os.path.join(llm_dir, "bug_report.md")
    lines = [
        "# Web E2E 缺陷开发清单",
        "",
        f"- 会话：`{bug_report.get('session_id', '')}`",
        f"- 缺陷总数：{bug_report.get('summary', {}).get('total_count', 0)}",
        f"- 产品 Bug：{bug_report.get('summary', {}).get('bug_count', 0)}",
        f"- Blocker：{bug_report.get('summary', {}).get('blocker_count', 0)}",
        "",
    ]
    bugs = bug_report.get("bugs", [])
    if not bugs:
        lines.append("## 结论\n\n没有记录到失败目标；这不等于所有目标已经核验。请查 `test_audit.json`。")
    for bug in bugs:
        lines.extend([
            f"## {bug.get('bug_id')} · {bug.get('title', '')}",
            "",
            f"- 类型：`{bug.get('kind')}`",
            f"- 严重度：`{bug.get('severity')}`",
            f"- 页面：`{bug.get('page', '')}`",
            "",
            "### 期望",
            "",
            bug.get("expected", "") or "（未填写）",
            "",
            "### 实际",
            "",
            bug.get("actual", "") or "（未填写）",
            "",
            "### 根因线索",
            "",
            bug.get("root_cause_hint", "") or "（暂无）",
            "",
            "### 修复方向",
            "",
            bug.get("fix_direction", "") or "（暂无）",
            "",
            "### 复现步骤",
            "",
        ])
        for step in bug.get("reproduction", {}).get("steps", []):
            line = (f"1. **#{step.get('seq')} {step.get('action')}** "
                    f"{step.get('detail', '')} "
                    f"（目的：{step.get('purpose', '')}；URL：`{step.get('url', '')}`）")
            page = step.get('page') or {}
            before, after = page.get('before_url'), page.get('after_url')
            if before:
                line += f'；操作前 → 操作后：`{before}` → `{after or "未知"}`'
            element = step.get('target_element') or {}
            if element:
                hint = element.get('test_id') or element.get('dom_id') or element.get('label') or element.get('dump_id')
                line += f'；目标元素：`{hint}`'
            readiness = step.get('shot_readiness')
            if readiness:
                line += f"；截图：{_readiness_label(readiness.get('status'))}"
            for item in step.get('downloads') or []:
                line += f"；下载：`{item.get('filename')}` (`{item.get('status')}`)"
            if step.get("toast"):
                line += f"；Toast：`{step.get('toast')}`"
            lines.append(line)
        if not bug.get("reproduction", {}).get("steps"):
            lines.append("1. （无步骤记录）")

        lines.extend(["", "### 关键接口", ""])
        apis = bug.get("apis", [])
        if not apis:
            lines.append("- （未捕获业务接口）")
        for api in apis:
            lines.extend([
                f"- **步骤 #{api.get('step_seq')} · {api.get('kind')} · "
                f"{api.get('method')} {api.get('status')}**",
                f"  - URL：`{api.get('url', '')}`",
                f"  - 请求参数：`{json.dumps(api.get('request', ''), ensure_ascii=False)}`",
                f"  - 响应：`{json.dumps(api.get('response', ''), ensure_ascii=False)}`",
            ])
            if api.get("request_body_file"):
                lines.append(f"  - 完整请求体：`../res/{api['request_body_file']}`")
            if api.get("response_body_file"):
                lines.append(f"  - 完整响应体：`../res/{api['response_body_file']}`")

        lines.extend(["", "### 证据", ""])
        evidence = bug.get("reproduction", {}).get("evidence", [])
        if evidence:
            for item in evidence:
                lines.append(f"- 步骤 #{item.get('step_seq')} · {item.get('type')}：`../res/{item.get('file')}`")
        else:
            lines.append("- （无截图/元素/Toast 证据文件）")
        lines.append("")

    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return json_path, md_path


def build_html(session_id, meta, records, nodes, goals, attachments, sediments, audit=None):
    audit = audit or build_audit(session_id, records, goals)
    records, goals = audit["steps"], audit["goals"]

    def step_link(seq):
        return f'<a href="#row-{seq}" onclick="jumpToRow({seq});return false">#{seq}</a>'

    def step_links(seqs):
        return ' · '.join(map(step_link, seqs)) or '—'

    route_rows = ''.join(
        f'<tr><th scope="row">{html_escape(r["route"])}</th>'
        f'<td>{step_links(r["source_steps"])}</td><td>{step_links(r["destination_steps"])}</td>'
        f'<td>{step_links(r["observed_steps"])}</td></tr>' for r in audit["routes"]
    ) or '<tr><td colspan="4">没有可用页面路由</td></tr>'
    # 1. 渲染树形 HTML（目标层级树）
    def render_node(key):
        node = nodes.get(key)
        if not node:
            return ""
        children_html = ""
        if node["children"]:
            children_html = "<ul>" + "".join(render_node(c) for c in node["children"]) + "</ul>"
        steps_html = ""
        for rec in node["steps"]:
            shot = rec.get("shot")
            dump_text = rec.get("dump_text")
            ev = f'<a href="../res/{shot}" target="_blank" onclick="event.stopPropagation()">📷</a>' if shot else ""
            if dump_text:
                ev += f' <a href="../res/{dump_text}" target="_blank" onclick="event.stopPropagation()">📋</a>'
            detail = rec.get("detail") or ""
            purpose = rec.get("purpose") or ""
            if not isinstance(purpose, str):
                purpose = " > ".join(str(x) for x in purpose) if isinstance(purpose, list) else str(purpose)
            nav = rec.get("nav") or []
            # 连续相同 nav 只在首次出现时渲染（树中避免重复堆叠；页面未切换时导航列值不变）
            nav_key = ">".join(nav) if nav else None
            if nav and nav_key == getattr(render_node, "_last_nav", None):
                nav_html = ""
            else:
                if nav:
                    render_node._last_nav = nav_key
                nav_html = f' <span class="nav">〈{" > ".join(html_escape(c) for c in nav)}〉</span>' if nav else ""
            gid = rec.get("gid")
            fork_tags = "".join(f' <span class="fork-{t}">[{_fork_label(t)}]</span>' for t in rec.get("fork_type", []))
            purpose_html = f' <span class="purpose">〔{html_escape(purpose)[:40]}〕</span>' if purpose else ""
            gid_html = f' <span class="gid">目标#{gid}</span>' if gid else ""
            steps_html += (
                f'<li class="step" data-seq="{rec.get("seq","")}" onclick="jumpToRow({rec.get("seq","")})"><span class="seq">#{rec.get("seq","")}</span> '
                f'<span class="act">{action_label(rec.get("action",""))}</span> '
                f'<span class="detail">{html_escape(detail)[:80]}</span>{purpose_html}{nav_html}{gid_html}{fork_tags} {ev}</li>'
            )
        if node.get("kind") == "goal":
            g = node.get("goal") or {}
            status = {"pending": "⏳", "pass": "✅", "fail": "❌"}.get(g.get("status"), "")
            label = f'目标 {html_escape(node["label"])} <span class="gstatus">{status}</span>'
        else:
            label = html_escape(node["label"])
        return (
            f'<li class="branch"><div class="branch-label" onclick="toggle(this)">'
            f'<span class="caret">▶</span> {label}</div>'
            f'<ul class="steps">{steps_html}</ul>{children_html}</li>'
        )

    tree_html = "<ul>" + "".join(render_node(c) for c in nodes.get("__root__", {}).get("top_children", [])) + "</ul>"
    if nodes.get("__root__", {}).get("steps"):
        tree_html += "<ul>" + render_node("__root__") + "</ul>"

    # 2. 汇聚全局网络请求 (VT Network Communications)，按真实调用时间 ts 正向排列
    all_network_apis = []
    api_data = {}
    for rec in records:
        seq = rec.get("seq")
        step_apis = []
        # 旧会话双数组优先：老记录的 apis 合并数组不含 _kind，双数组才是其权威分类来源
        cur_apis_direct = rec.get("apis_direct") or []
        cur_apis_indirect = rec.get("apis_indirect") or []
        if cur_apis_direct or cur_apis_indirect:
            for a in cur_apis_direct:
                ca = dict(a)
                ca["_kind"] = "direct"
                ca["_seq"] = seq
                step_apis.append(ca)
            for a in cur_apis_indirect:
                ca = dict(a)
                ca["_kind"] = "indirect"
                ca["_seq"] = seq
                step_apis.append(ca)
        elif rec.get("apis"):
            # 新契约：apis 单份数组，每条自带 _kind（事件级判定）
            for a in rec.get("apis"):
                ca = dict(a)
                ca["_kind"] = a.get("_kind") or "indirect"
                ca["_seq"] = seq
                step_apis.append(ca)
        all_network_apis.extend(step_apis)

    # 严格按调用时间戳 ts 升序排列（没有 ts 的按步骤发生顺序/兜底递增）
    all_network_apis.sort(key=lambda a: (a.get("ts") or 0, a.get("_seq") or 0))

    # 构造 Network Communications 表格行
    network_rows = ""
    for idx, na in enumerate(all_network_apis):
        seq = na.get("_seq")
        _k = na.get("_kind")
        kind_txt = "直接" if _k == "direct" else "次生"
        extra_tags = ""
        if na.get("_nav"):
            extra_tags += ' <span class="api-kind" title="页面导航请求">导航</span>'
        if na.get("_noise"):
            extra_tags += ' <span class="api-kind" title="心跳/长轮询类常驻连接，已降噪">心跳</span>'
        kind_badge = ('<span class="api-kind direct">直接</span>' if _k == "direct" else '<span class="api-kind">次生</span>') + extra_tags
        method = str(na.get("method", "GET")).upper()
        status = na.get("status", 200)
        status_cls = "" if (isinstance(status, int) and 200 <= status < 400) else "err"
        _fr = na.get("frame_url") or ""
        _fo = ""
        if _fr:
            try:
                _fo = urlparse(_fr).netloc
            except Exception:
                _fo = _fr[:40]
        _dur = na.get("duration_ms")
        _dur_txt = (f"{_dur}ms" if isinstance(_dur, int) and _dur >= 0 else "")
        _tip = html_escape((("发起frame: " + _fo) if _fo else "") + ((" | 耗时: " + _dur_txt) if _dur_txt else "") or na.get("url",""))
        network_rows += (
            f'<tr class="net-row" onclick="showApiByUrlAndTs({seq}, {html_escape(json.dumps(na.get("url", "")))}, {na.get("ts") or 0})">'
            f'<td><span class="vt-badge badge-neutral">#{seq}</span></td>'
            f'<td>{kind_badge}</td>'
            f'<td><span class="api-m {html_escape(method).lower()}">{html_escape(method)}</span></td>'
            f'<td class="net-url-cell"><span class="net-url" title="{_tip}">{html_escape(na.get("url",""))}'
            + (f' <span class="api-kind" style="opacity:.75">{_dur_txt}</span>' if _dur_txt else '')
            + (f' <span class="api-kind" style="opacity:.75" title="{html_escape(_fr)}">{html_escape(_fo)}</span>' if _fo and _fo not in na.get("url","") else '')
            + '</span></td>'
            f'<td><span class="vt-status-pill {status_cls}">{html_escape(str(status))}</span></td>'
            f'<td><a href="#row-{seq}" onclick="event.stopPropagation();jumpToRow({seq})" class="vt-link">查看步骤</a></td>'
            f'</tr>'
        )
    if not network_rows:
        network_rows = '<tr><td colspan="6" class="empty-cell">会话期间未捕获到 HTTP 网络请求</td></tr>'

    # 3. 构造线性流水审计表格 (Audit Timeline - 完整保留步骤)
    goal_by_id = {g.get("id"): g for g in (goals or [])}
    rows = ""
    for rec in records:
        shot = rec.get("shot")
        dump_text = rec.get("dump_text")
        toast_shot = rec.get("toast_shot")
        shot_skipped = bool(rec.get("shot_skipped"))
        ev = f'<a href="../res/{shot}" target="_blank">📷</a>' if shot else ""
        if dump_text:
            ev += f' <a href="../res/{dump_text}" target="_blank">📋</a>'
        if toast_shot:
            ev += f' <a href="../res/{toast_shot}" target="_blank" title="提示即时取证截图">🔔</a>'
        # 需求 1.4：页面无变化而主动跳过截图（与“无证据”语义不同，需明确区分）
        readiness = rec.get("shot_readiness") or {}
        if readiness:
            status = readiness.get("status")
            ev += (f'<div class="{("badge-skip" if status in ("ready", "skipped_unchanged") else "pending-line")}" '
                   f'title="{html_escape(json.dumps(readiness, ensure_ascii=False))}">{_readiness_label(status)}</div>')
        elif shot_skipped:
            ev += ' <span class="badge-skip" title="页面元素/内容与上次一致，已跳过截图">跳过截图</span>'
        elif shot:
            ev += ' <span class="badge-skip">旧记录 · 就绪未知</span>'
        if not ev:
            ev = "-"

        apis_html = ""
        apis = rec.get("apis")
        apis_direct = rec.get("apis_direct") or []
        apis_indirect = rec.get("apis_indirect") or []
        if apis_direct or apis_indirect:
            # 旧会话双数组优先（权威分类来源，见 Network 表同款判定）
            def _tag(a):
                return "direct" if a in apis_direct else "indirect"
            all_apis = apis_direct + apis_indirect
            all_apis.sort(key=lambda a: a.get("ts") or 0)
            api_data.setdefault(str(rec.get("seq")), all_apis)
            def _row(a, i, kind):
                tag = '<span class="api-kind direct">直接</span>' if kind == "direct" else '<span class="api-kind">次生</span>'
                return (
                    f'<div class="api-row" title="点击查看接口详情" onclick="showApiModal({rec.get("seq")}, {i})">'
                    f'{tag}'
                    f'<span class="api-m {html_escape(str(a.get("method","?"))).lower()}">{html_escape(a.get("method","?"))}</span>'
                    f'<span class="api-u">{html_escape(a.get("url",""))}</span>'
                    f'<span class="api-s">{html_escape(str(a.get("status","?")))}</span></div>'
                )
            items = "".join(_row(a, i, _tag(a)) for i, a in enumerate(all_apis))
            apis_html = f'<div class="api-list">{items}</div>'
        elif apis:
            # 新契约：单份数组，每条自带 _kind（事件级判定），支持导航/长连接/耗时标注
            all_apis = list(apis)
            all_apis.sort(key=lambda a: (a.get("init_ts") or a.get("ts") or 0))
            api_data.setdefault(str(rec.get("seq")), all_apis)

            def _row_new(a, i):
                _k = a.get("_kind")
                tag = ('<span class="api-kind direct">直接</span>' if _k == "direct" else '<span class="api-kind">次生</span>')
                if a.get("_nav"):
                    tag += ' <span class="api-kind" title="页面导航请求">导航</span>'
                if a.get("_noise"):
                    tag += ' <span class="api-kind" title="心跳/长轮询类常驻连接，已降噪">心跳</span>'
                _dur = a.get("duration_ms")
                _dur_html = (f' <span class="api-s">{_dur}ms</span>' if isinstance(_dur, int) and _dur >= 0 else "")
                return (
                    f'<div class="api-row" title="点击查看接口详情" onclick="showApiModal({rec.get("seq")}, {i})">'
                    f'{tag}'
                    f'<span class="api-m {html_escape(str(a.get("method","?"))).lower()}">{html_escape(a.get("method","?"))}</span>'
                    f'<span class="api-u">{html_escape(a.get("url",""))}</span>'
                    f'<span class="api-s">{html_escape(str(a.get("status","?")))}</span>'
                    f'{_dur_html}</div>'
                )
            items = "".join(_row_new(a, i) for i, a in enumerate(all_apis))
            apis_html = f'<div class="api-list">{items}</div>'

        purpose = rec.get("purpose") or ""
        if not isinstance(purpose, str):
            purpose = " > ".join(str(x) for x in purpose) if isinstance(purpose, list) else str(purpose)
        nav = rec.get("nav") or []
        gid = rec.get("gid")
        goal_title = f"#{gid} {(goal_by_id.get(gid, {}).get('title') or '')[:24]}" if gid else "-"
        purpose_html = f'<div class="step-purpose">{html_escape(purpose)[:60]}</div>' if purpose else ""
        nav_html = f'<div class="step-nav">{" &gt; ".join(html_escape(c) for c in nav)}</div>' if nav else ""
        target = rec.get("target_element") or {}
        label = rec.get("element") or target.get("label")
        el_attrs = ', '.join(f'{key}={target[key]}' for key in ('tag', 'role', 'dom_id', 'test_id', 'name', 'dump_id') if target.get(key) is not None)
        el_tag = f' <span class="element" title="{html_escape(el_attrs)}">{html_escape(label or el_attrs)}</span>' if label or el_attrs else ''
        page = rec["page"]
        if page['before_url']:
            route_html = f'操作前：{html_escape(page["before_url"])}<br>操作后：{html_escape(page["after_url"] or "未知")}'
            route_html += ' <small>（新标签页）</small>' if page['transition'] == 'new_tab' else ''
        else:
            route_html = '记录页面：' + html_escape(page['observed_url'] or page['after_url'] or '未知')
        goal_html = (f'<a href="#goal-{gid}">{html_escape(goal_title)}</a>' if gid in goal_by_id else
                     html_escape(f'未找到目标 #{gid}' if gid is not None else '会话准备／未归属'))
        act_raw = str(rec.get("action", ""))
        act_clean = act_raw.replace(":", "-")
        # 需求 1.2 / 2.2：接口超阈值未响应与 Toast 提示的可见标记（悬停可看 URL / 全文）
        extra_html = ('<div class="pending-line">源页已关闭；点击返回状态未确认</div>'
                      if rec.get('action_outcome') == 'source_closed_action_unconfirmed' else '')
        _pa = rec.get("pending_api") or []
        if _pa:
            _tip = html_escape(" ; ".join(str(u) for u in _pa[:5]))
            extra_html += (f'<div class="pending-line" title="{_tip}">'
                           f'⚠ 接口超阈值未响应（{len(_pa)}）</div>')
        _toast = rec.get("toast")
        if _toast:
            extra_html += (f'<div class="toast-line" title="操作后即时捕获的提示">'
                           f'🔔 {html_escape(str(_toast))[:80]}</div>')
        for item in rec.get('downloads', []):
            label = html_escape(item.get('filename') or '浏览器下载')
            state = html_escape(item.get('status') or 'unknown')
            extra_html += f'<div title="{html_escape(item.get("url"))}">下载：{label} · {state}'
            if item.get('file'):
                extra_html += f' <a href="../{html_escape(item["file"])}" download>保存证据</a>'
            extra_html += '</div>'
        if rec.get('download_probe') == 'unavailable':
            extra_html += '<div>下载探测不可用</div>'
        rows += (
            f'<tr id="row-{rec.get("seq","")}" data-seq="{rec.get("seq","")}" data-action="{html_escape(act_clean)}">'
            f'<td><span class="seq-badge">#{rec.get("seq","")}</span></td>'
            f'<td>{goal_html}</td>'
            f'<td>{nav_html}</td>'
            f'<td><span class="act-badge">{action_label(rec.get("action",""))}</span>{el_tag}</td>'
            f'<td>{purpose_html}</td>'
            f'<td>{html_escape(rec.get("detail") or "")[:80]}{apis_html}{extra_html}</td>'
            f'<td class="step-url">{route_html}</td>'
            f'<td class="ev">{ev}</td></tr>'
        )

    # 4. 测试目标与预期表格
    goal_rows = ""
    if goals:
        for g in goals:
            status = {"pending": "⏳ 待校验", "pass": "✅ 通过", "fail": "❌ 失败(BUG)"}.get(g.get("status"), g.get("status"))
            status_cls = "pass" if g.get("status") == "pass" else ("fail" if g.get("status") == "fail" else "pending")
            goal_rows += (
                f'<tr id="goal-{g["id"]}"><td><span class="vt-badge badge-neutral">#{g.get("id")}</span></td>'
                f'<td><strong>{html_escape(g.get("title") or "")}</strong><br>步骤：{step_links(g["step_seqs"])}'
                f'<br>校验：{step_links(g["verify_seqs"])}</td>'
                f'<td>{html_escape(g.get("expected") or "")}</td>'
                f'<td>{html_escape(g.get("actual") or "")}</td>'
                f'<td><span class="vt-status-pill {status_cls}">{html_escape(status)}</span></td></tr>'
            )
    else:
        goal_rows = '<tr><td colspan="5" class="empty-cell">未登记测试目标</td></tr>'

    # 5. Bug 列表
    bugs = [g for g in goals if g.get("bug") or g.get("status") == "fail"]
    bug_rows = ""
    if bugs:
        for g in bugs:
            bug_rows += (
                f'<tr><td><span class="vt-badge badge-neutral">#{g.get("id")}</span></td>'
                f'<td><strong>{html_escape(g.get("title") or "")}</strong></td>'
                f'<td>{html_escape(g.get("expected") or "")}</td>'
                f'<td style="color:var(--danger)">{html_escape(g.get("actual") or "")}</td></tr>'
            )
    else:
        bug_rows = '<tr><td colspan="4" class="empty-cell">没有记录到失败目标；未校验项目见目标结果。</td></tr>'

    # 6. 测试附件
    attach_rows = ""
    if attachments:
        for a in attachments:
            attach_rows += (
                f'<tr><td>{html_escape(a["name"])}</td><td>{a["size"]} B</td>'
                f'<td><a href="../attach/{html_escape(a["name"])}" target="_blank" class="vt-link">下载</a></td></tr>'
            )
    else:
        attach_rows = '<tr><td colspan="3" class="empty-cell">（无测试附件）</td></tr>'

    # 7. 本次沉淀经验
    sed_rows = ""
    if sediments:
        for s in sediments:
            sed_rows += (
                f'<tr><td><strong>{html_escape(s.get("title") or "")}</strong></td>'
                f'<td>{html_escape(s.get("symptom") or "")}</td>'
                f'<td>{html_escape(s.get("solution") or "")[:70]}</td>'
                f'<td><code>{html_escape(s.get("path") or "")}</code></td></tr>'
            )
    else:
        sed_rows = '<tr><td colspan="4" class="empty-cell">（本次测试未触发经验沉淀）</td></tr>'

    # 机器友好结构数据包
    machine_report = {
        **audit,
        "generated_at": time.strftime('%Y-%m-%d %H:%M:%S'),
        "meta": meta,
        "goals": goals or [],
        "steps_count": len(records),
        "bugs_count": len(bugs),
        "network_requests_count": len(all_network_apis),
        "steps": records,
        "sediments": sediments or [],
        "attachments": attachments or []
    }
    machine_json = json.dumps(machine_report, ensure_ascii=False).replace("</", "<" + chr(92) + "/")

    pass_count = len([g for g in goals if g.get("status") == "pass"])
    fail_count = len(bugs)
    total_goals = len(goals)

    html = f"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<title>VirusTotal Web E2E Behavior Report - {html_escape(session_id)}</title>
<style>
/* VirusTotal Behavior Tab Style Layout & Design Tokens */
:root {{
  --primary: #0b4dda;
  --primary-emph: #062b79;
  --primary-subtle: #cfddfc;
  --success: #39ac4c;
  --success-subtle: #ecf9ee;
  --danger: #c52420;
  --danger-subtle: #fae1e0;
  --warning: #e57300;
  --warning-subtle: #fff2e5;
  --info: #007be6;
  --info-subtle: #e5f3ff;
  --bg: #f7f9fa;
  --card: #ffffff;
  --ink: #1e293b;
  --muted: #64748b;
  --line: #e2e8f0;
  --line-soft: #f1f5f9;
  --sidebar-bg: #ffffff;
  --radius: 0.375rem;
  --sidebar-w: 240px;
}}
* {{ box-sizing: border-box; }}
html {{ scroll-behavior: smooth; }}
body {{
  font-family: Roboto, -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif;
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font-size: 13px;
  line-height: 1.5;
  -webkit-font-smoothing: antialiased;
}}

/* 顶部导航条 VT Topbar */
.vt-topbar {{
  position: sticky;
  top: 0;
  z-index: 1000;
  background: #002244;
  color: #fff;
  padding: 10px 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  box-shadow: 0 1px 3px rgba(0,0,0,0.12);
}}
.vt-topbar .brand {{
  display: flex;
  align-items: center;
  gap: 12px;
}}
.vt-logo {{
  font-weight: 700;
  font-size: 15px;
  letter-spacing: 0.5px;
  color: #ffffff;
  display: flex;
  align-items: center;
  gap: 8px;
}}
.vt-logo-icon {{
  display: inline-block;
  width: 22px;
  height: 22px;
  background: var(--primary);
  border-radius: 4px;
  text-align: center;
  line-height: 22px;
  font-size: 12px;
  font-weight: 900;
  color: #fff;
}}
.vt-topbar-chips {{
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}}
.vt-chip {{
  background: rgba(255,255,255,0.08);
  border: 1px solid rgba(255,255,255,0.15);
  border-radius: var(--radius);
  padding: 3px 10px;
  font-size: 12px;
  color: #e2e8f0;
  font-family: "Roboto Mono", Consolas, monospace;
}}
.vt-chip.pass {{
  background: rgba(57,172,76,0.18);
  border-color: rgba(57,172,76,0.3);
  color: #86efac;
}}
.vt-chip.fail {{
  background: rgba(197,36,32,0.18);
  border-color: rgba(197,36,32,0.3);
  color: #fca5a5;
}}

/* 主框架：双栏布局 Sidebar + Content */
.vt-layout {{
  display: flex;
  max-width: 1600px;
  margin: 0 auto;
  padding: 20px 24px 80px;
  gap: 24px;
  align-items: flex-start;
}}

/* 左侧 Sticky 导航栏 */
.vt-sidebar {{
  width: var(--sidebar-w);
  flex-shrink: 0;
  position: sticky;
  top: 60px;
  background: var(--sidebar-bg);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: 12px 8px;
  box-shadow: 0 1px 3px rgba(0,0,0,0.03);
  max-height: calc(100vh - 80px);
  overflow-y: auto;
}}
.vt-nav-group-title {{
  font-size: 11px;
  text-transform: uppercase;
  color: var(--muted);
  font-weight: 700;
  padding: 8px 12px 4px;
  letter-spacing: 0.5px;
}}
.vt-nav-item {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px;
  color: var(--ink);
  text-decoration: none;
  border-radius: var(--radius);
  font-size: 13px;
  font-weight: 500;
  transition: background 0.15s, color 0.15s;
  margin-bottom: 2px;
}}
.vt-nav-item:hover {{
  background: #f1f5f9;
  color: var(--primary);
}}
.vt-nav-item.active {{
  background: var(--primary-subtle);
  color: var(--primary);
  font-weight: 600;
}}
.vt-nav-badge {{
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 10px;
  background: #e2e8f0;
  color: #475569;
  font-family: "Roboto Mono", Consolas, monospace;
}}
.vt-nav-item.active .vt-nav-badge {{
  background: var(--primary);
  color: #fff;
}}
.vt-nav-badge.danger {{
  background: var(--danger-subtle);
  color: var(--danger);
}}

/* 右侧内容容器 */
.vt-content {{
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 20px;
  padding-bottom: 70vh;
}}

/* VT 风格卡片 */
.vt-card {{
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: 0 1px 2px rgba(0,0,0,0.02);
  overflow: hidden;
  scroll-margin-top: 72px;
}}
.vt-card-header {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 18px;
  background: #f8fafc;
  border-bottom: 1px solid var(--line);
  user-select: none;
}}
.vt-card-header h2 {{
  margin: 0;
  font-size: 14px;
  font-weight: 700;
  color: var(--ink);
  display: flex;
  align-items: center;
  gap: 8px;
}}
.vt-card-count {{
  font-size: 11px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 12px;
  background: #e2e8f0;
  color: #475569;
  font-family: "Roboto Mono", Consolas, monospace;
}}
.vt-card-count.pass {{
  background: var(--success-subtle);
  color: var(--success);
}}
.vt-card-count.fail {{
  background: var(--danger-subtle);
  color: var(--danger);
}}
.vt-card-collapse-btn {{
  background: none;
  border: none;
  cursor: pointer;
  color: var(--muted);
  font-size: 12px;
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 4px 8px;
  border-radius: 4px;
}}
.vt-card-collapse-btn:hover {{
  background: #e2e8f0;
  color: var(--ink);
}}
.vt-card-body {{
  padding: 16px 18px;
}}
.vt-card-body.no-padding {{
  padding: 0;
}}
.vt-card.is-collapsed .vt-card-body {{
  display: none;
}}
.vt-card.is-collapsed .vt-card-collapse-btn .caret {{
  transform: rotate(-90deg);
}}

/* 概览仪表盘卡片 */
.overview-grid {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 14px;
  padding: 16px 18px;
}}
.overview-box {{
  background: #f8fafc;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: 12px 14px;
}}
.overview-box .label {{
  font-size: 11px;
  color: var(--muted);
  font-weight: 600;
  text-transform: uppercase;
  margin-bottom: 4px;
}}
.overview-box .value {{
  font-size: 18px;
  font-weight: 700;
  color: var(--ink);
  font-family: "Roboto Mono", Consolas, monospace;
}}
.overview-box .meta-sub {{
  font-size: 11px;
  color: var(--muted);
  margin-top: 4px;
  word-break: break-all;
}}

/* 表格公用设计 (VT Tables) */
.vt-table {{
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
  text-align: left;
}}
.vt-table th {{
  background: #f8fafc;
  color: #475569;
  font-weight: 600;
  padding: 9px 12px;
  border-bottom: 1px solid var(--line);
  white-space: nowrap;
  font-size: 11.5px;
  text-transform: uppercase;
  letter-spacing: 0.3px;
}}
.vt-table td {{
  padding: 9px 12px;
  border-bottom: 1px solid var(--line-soft);
  vertical-align: middle;
}}
.vt-table tr:last-child td {{
  border-bottom: none;
}}
.vt-table tbody tr:hover {{
  background: #f8fafc;
}}

/* 徽章 Badge & Pills */
.vt-badge {{
  display: inline-block;
  padding: 2px 7px;
  border-radius: 3px;
  font-size: 11px;
  font-weight: 500;
  font-family: "Roboto Mono", Consolas, monospace;
}}
.badge-neutral {{
  background: #f1f5f9;
  color: #475569;
}}
.vt-status-pill {{
  display: inline-block;
  padding: 2px 8px;
  border-radius: 10px;
  font-size: 11px;
  font-weight: 600;
  background: var(--success-subtle);
  color: var(--success);
}}
.vt-status-pill.err, .vt-status-pill.fail {{
  background: var(--danger-subtle);
  color: var(--danger);
}}
.vt-status-pill.pending {{
  background: var(--warning-subtle);
  color: var(--warning);
}}
.vt-link {{
  color: var(--primary);
  text-decoration: none;
  font-size: 11.5px;
}}
.vt-link:hover {{
  text-decoration: underline;
}}

/* 审计流水表格控制栏 */
.timeline-filter-bar {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 18px;
  background: #ffffff;
  border-bottom: 1px solid var(--line);
  flex-wrap: wrap;
}}
.filter-tags {{
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}}
.filter-btn {{
  background: #f1f5f9;
  border: 1px solid #e2e8f0;
  border-radius: 14px;
  padding: 3px 10px;
  font-size: 11.5px;
  cursor: pointer;
  color: #475569;
  transition: all 0.15s;
}}
.filter-btn:hover {{
  background: #e2e8f0;
}}
.filter-btn.active {{
  background: var(--primary);
  color: #fff;
  border-color: var(--primary);
}}
.search-input {{
  padding: 5px 10px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  font-size: 12px;
  width: 240px;
  outline: none;
}}
.search-input:focus {{
  border-color: var(--primary);
}}

/* 步骤明细具体字段样式 */
.element {{
  color: var(--primary);
  font-size: 11px;
  font-family: "Roboto Mono", Consolas, monospace;
  margin-left: 4px;
}}
.seq-badge {{
  font-family: "Roboto Mono", Consolas, monospace;
  color: #64748b;
  font-weight: 600;
}}
.act-badge {{
  display: inline-block;
  padding: 1px 6px;
  border-radius: 3px;
  font-size: 11px;
  font-weight: 500;
  background: var(--info-subtle);
  color: var(--primary);
}}
.step-nav {{
  color: #7b1fa2;
  font-size: 11px;
  font-family: "Roboto Mono", Consolas, monospace;
}}
.step-purpose {{
  color: var(--warning);
  font-size: 11px;
}}
.step-url {{
  font-family: "Roboto Mono", Consolas, monospace;
  font-size: 11px;
  color: #475569;
  word-break: break-all;
}}

/* 证据列 */
td.ev {{
  white-space: nowrap;
}}
td.ev a {{
  text-decoration: none;
  font-size: 14px;
  margin-right: 6px;
  display: inline-block;
  vertical-align: middle;
}}
td.ev a:hover {{
  opacity: 0.7;
}}
.badge-skip {{
  display: inline-block;
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 3px;
  background: #eef2f7;
  color: #64748b;
  border: 1px solid #dbe3ec;
  white-space: nowrap;
}}
.pending-line {{
  margin-top: 4px;
  font-size: 11px;
  color: var(--warning);
  background: var(--warning-subtle);
  border: 1px solid #f0d9bf;
  border-radius: 3px;
  padding: 1px 6px;
  display: inline-block;
  cursor: help;
}}
.toast-line {{
  margin-top: 4px;
  font-size: 11px;
  color: var(--success);
  background: var(--success-subtle);
  border: 1px solid #cfe9d4;
  border-radius: 3px;
  padding: 1px 6px;
  display: inline-block;
}}

/* 接口微标与列表 */
.api-list {{
  max-width: 320px;
  margin-top: 4px;
}}
.api-row {{
  display: flex;
  gap: 6px;
  align-items: center;
  white-space: nowrap;
  overflow: hidden;
  cursor: pointer;
  padding: 2px 4px;
  border-radius: 3px;
  font-size: 11.5px;
}}
.api-row:hover {{
  background: var(--info-subtle);
}}
.api-row .api-m {{
  font-weight: 600;
  padding: 0 4px;
  border-radius: 2px;
  background: #e2e8f0;
  flex: none;
  font-size: 10.5px;
  font-family: "Roboto Mono", Consolas, monospace;
}}
.api-row .api-m.get {{
  background: var(--success-subtle);
  color: var(--success);
}}
.api-row .api-m.post {{
  background: var(--info-subtle);
  color: var(--primary);
}}
.api-row .api-u {{
  overflow: hidden;
  text-overflow: ellipsis;
  flex: 1;
  min-width: 0;
  font-family: "Roboto Mono", Consolas, monospace;
  color: var(--primary);
}}
.api-row .api-s {{
  flex: none;
  color: var(--muted);
  font-size: 11px;
}}
.api-kind {{
  flex: none;
  font-size: 10px;
  padding: 0 4px;
  border-radius: 3px;
  background: var(--warning-subtle);
  color: var(--warning);
}}
.api-kind.direct {{
  background: var(--success-subtle);
  color: var(--success);
}}

/* Network 表格专用列 */
.net-url-cell {{
  max-width: 480px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}}
.net-url {{
  font-family: "Roboto Mono", Consolas, monospace;
  color: var(--primary);
  font-size: 11.5px;
}}
.net-row {{
  cursor: pointer;
}}
.net-row:hover {{
  background: #eff6ff !important;
}}
.empty-cell {{
  text-align: center;
  color: var(--muted);
  padding: 24px !important;
}}

/* 树形链路展示 (Tree) */
#tree {{
  padding: 12px 16px;
  font-size: 13px;
}}
#tree ul {{
  list-style: none;
  padding-left: 20px;
  margin: 4px 0;
}}
.branch-label {{
  cursor: pointer;
  font-weight: 600;
  padding: 4px 8px;
  border-radius: 4px;
  display: inline-block;
  color: var(--primary);
}}
.branch-label:hover {{
  background: var(--info-subtle);
}}
.caret {{
  display: inline-block;
  transition: transform 0.15s;
  color: var(--primary);
  font-size: 11px;
}}
.collapsed > .branch-label .caret {{
  transform: rotate(90deg);
}}
.collapsed > ul {{
  display: none;
}}
.step {{
  font-size: 12.5px;
  color: #334155;
  margin: 2px 0;
  padding: 4px 8px;
  border-left: 2px solid var(--line);
  cursor: pointer;
}}
.step:hover {{
  background: #f8fafc;
}}
.seq {{
  color: #94a3b8;
  font-family: "Roboto Mono", Consolas, monospace;
}}
.act {{
  background: var(--info-subtle);
  border-radius: 3px;
  padding: 0 5px;
  color: var(--primary);
  font-weight: 500;
}}
.gstatus {{
  font-size: 12px;
  margin-left: 6px;
}}
.nav {{
  color: #7b1fa2;
  font-size: 11px;
  font-family: "Roboto Mono", Consolas, monospace;
}}
.purpose {{
  color: var(--warning);
  font-size: 11px;
}}
.gid {{
  color: var(--primary);
  font-size: 11px;
}}
.fork-branch {{ background: var(--info-subtle); color: var(--primary); border-radius: 3px; padding: 0 4px; font-size: 10px; }}
.fork-jump {{ background: var(--success-subtle); color: var(--success); border-radius: 3px; padding: 0 4px; font-size: 10px; }}
.fork-tab {{ background: #f3e5f5; color: #7b1fa2; border-radius: 3px; padding: 0 4px; font-size: 10px; }}
.fork-dialog {{ background: var(--warning-subtle); color: var(--warning); border-radius: 3px; padding: 0 4px; font-size: 10px; }}
.fork-retry {{ background: #fff8e1; color: #f57f17; border-radius: 3px; padding: 0 4px; font-size: 10px; }}

/* 模态弹窗 (API Details Modal) */
#api-modal {{
  position: fixed;
  inset: 0;
  background: rgba(0,0,0,0.5);
  z-index: 9999;
  display: flex;
  align-items: center;
  justify-content: center;
  overscroll-behavior: contain;
}}
.am-panel {{
  background: var(--card);
  width: min(980px, 95vw);
  height: min(88vh, 900px);
  border-radius: 6px;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  box-shadow: 0 20px 25px -5px rgba(0,0,0,0.2), 0 10px 10px -5px rgba(0,0,0,0.04);
}}
.am-head {{
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 12px 24px;
  background: #002244;
  color: #fff;
  flex: none;
}}
.am-head-left {{
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}}
.am-method {{
  font-weight: 600;
  font-size: 11.5px;
  padding: 3px 8px;
  border-radius: 3px;
  background: rgba(255,255,255,0.15);
  color: #fff;
  flex: none;
  font-family: "Roboto Mono", Consolas, monospace;
}}
.am-title {{
  font-size: 13px;
  color: #e2e8f0;
  font-family: "Roboto Mono", Consolas, monospace;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}}
.am-head-right {{
  display: flex;
  align-items: center;
  gap: 12px;
  flex: none;
}}
.am-status {{
  font-size: 12px;
  font-weight: 600;
  padding: 3px 10px;
  border-radius: var(--radius);
  background: var(--success);
  color: #fff;
}}
.am-status.err {{
  background: var(--danger);
}}
.am-close {{
  cursor: pointer;
  font-size: 18px;
  padding: 0 8px;
  border-radius: 4px;
  color: #e2e8f0;
}}
.am-close:hover {{
  background: rgba(255,255,255,0.15);
  color: #fff;
}}
.am-body {{
  overflow-y: auto;
  padding: 20px 24px;
  flex: 1;
  overscroll-behavior: contain;
}}
body.modal-open {{
  overflow: hidden;
}}
.am-url {{
  font-family: "Roboto Mono", Consolas, monospace;
  font-size: 12px;
  word-break: break-all;
  background: #f8fafc;
  border: 1px solid var(--line);
  padding: 10px 12px;
  border-radius: 4px;
  margin-bottom: 16px;
  color: #334155;
}}
.am-sec {{
  font-weight: 700;
  font-size: 13px;
  margin: 18px 0 8px;
  color: var(--ink);
  text-transform: uppercase;
  letter-spacing: 0.3px;
  border-bottom: 1px solid var(--line);
  padding-bottom: 4px;
}}
.am-sub {{
  font-size: 12px;
  color: var(--muted);
  margin: 10px 0 4px;
  font-weight: 600;
}}
.am-pre {{
  background: #f8fafc;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: 10px 12px;
  overflow: auto;
  max-height: 260px;
  white-space: pre-wrap;
  word-break: break-all;
  font-size: 11.5px;
  font-family: "Roboto Mono", Consolas, monospace;
  margin: 2px 0 10px;
  color: var(--ink);
}}
.am-table {{
  border-collapse: collapse;
  font-size: 12px;
  margin: 2px 0 10px;
  width: 100%;
}}
.am-table td {{
  border: 1px solid var(--line);
  padding: 4px 10px;
  word-break: break-all;
}}
.am-table .am-k {{
  width: 240px;
  color: var(--muted);
  background: #f8fafc;
  font-family: "Roboto Mono", Consolas, monospace;
}}

/* 回到顶部悬浮球 */
#back-top {{
  position: fixed;
  right: 24px;
  bottom: 24px;
  z-index: 999;
  width: 38px;
  height: 38px;
  border-radius: 50%;
  background: var(--primary);
  color: #fff;
  border: none;
  font-size: 16px;
  cursor: pointer;
  box-shadow: 0 2px 8px rgba(0,0,0,0.15);
  display: none;
}}
#back-top:hover {{
  background: var(--primary-emph);
}}
</style>
</head>
<body>

<!-- 顶部导航 Topbar -->
<div class="vt-topbar">
  <div class="brand">
    <div class="vt-logo"><span class="vt-logo-icon">E2E</span> TEST REPORT</div>
  </div>
  <div class="vt-topbar-chips">
    <span class="vt-chip">会话 {html_escape(session_id)}</span>
    <span class="vt-chip">{time.strftime('%Y-%m-%d %H:%M:%S')}</span>
    <span class="vt-chip">步骤 {len(records)}</span>
    <span class="vt-chip {('pass' if fail_count==0 else 'fail')}">目标 {pass_count}/{total_goals} 通过</span>
    {f'<span class="vt-chip fail">{fail_count} 缺陷</span>' if fail_count>0 else ''}
  </div>
</div>

<!-- 主体双栏布局 -->
<div class="vt-layout">
  <!-- 左侧 Sticky 导航栏 -->
  <aside class="vt-sidebar">
    <div class="vt-nav-group-title">Navigation</div>
    <a href="#sec-overview" class="vt-nav-item active" data-target="sec-overview">
      <span>会话总览</span>
      <span class="vt-nav-badge">INFO</span>
    </a>
    <a href="#sec-goals" class="vt-nav-item" data-target="sec-goals">
      <span>测试目标与结果</span>
      <span class="vt-nav-badge">{len(goals)}</span>
    </a>
    <a href="#sec-tree" class="vt-nav-item" data-target="sec-tree">
      <span>链路执行树</span>
      <span class="vt-nav-badge">{len(nodes.get("__root__", {}).get("top_children", []))}</span>
    </a>
    <a href="#sec-timeline" class="vt-nav-item" data-target="sec-timeline">
      <span>审计流水明细</span>
      <span class="vt-nav-badge">{len(records)}</span>
    </a>
    <a href="#sec-routes" class="vt-nav-item" data-target="sec-routes">
      <span>页面路由索引</span><span class="vt-nav-badge">{len(audit['routes'])}</span>
    </a>
    <a href="#sec-network" class="vt-nav-item" data-target="sec-network">
      <span>网络通讯 HTTP</span>
      <span class="vt-nav-badge">{len(all_network_apis)}</span>
    </a>
    <a href="#sec-bugs" class="vt-nav-item" data-target="sec-bugs">
      <span>缺陷跟踪</span>
      <span class="vt-nav-badge {('danger' if len(bugs)>0 else '')}">{len(bugs)}</span>
    </a>
    <a href="#sec-sediments" class="vt-nav-item" data-target="sec-sediments">
      <span>经验知识沉淀</span>
      <span class="vt-nav-badge">{len(sediments)}</span>
    </a>
    <a href="#sec-attach" class="vt-nav-item" data-target="sec-attach">
      <span>测试附件</span>
      <span class="vt-nav-badge">{len(attachments)}</span>
    </a>
  </aside>

  <!-- 右侧内容区域 -->
  <main class="vt-content">
    
    <!-- Section 1: Overview 仪表盘 -->
    <section id="sec-overview" class="vt-card">
      <div class="vt-card-header">
        <h2>会话总览 (Overview)</h2>
        <button class="vt-card-collapse-btn" onclick="toggleCard(this)"><span class="caret">▼</span> 折叠</button>
      </div>
      <div class="vt-card-body no-padding">
        <div class="overview-grid">
          <div class="overview-box">
            <div class="label">Browser & Engine</div>
            <div class="value" style="font-size:14px">{html_escape(os.path.basename(meta.get('browser_exe','Edge/Chrome')))}</div>
            <div class="meta-sub">{html_escape(meta.get('browser_exe','N/A'))}</div>
          </div>
          <div class="overview-box">
            <div class="label">Scope Whitelist</div>
            <div class="value" style="font-size:14px">{len(meta.get('prefixes',[]))} 前缀</div>
            <div class="meta-sub">{html_escape(', '.join(meta.get('prefixes',[])))}</div>
          </div>
          <div class="overview-box">
            <div class="label">Execution Steps</div>
            <div class="value">{len(records)}</div>
            <div class="meta-sub">完整有序执行记录</div>
          </div>
          <div class="overview-box">
            <div class="label">Network HTTP Requests</div>
            <div class="value">{len(all_network_apis)}</div>
            <div class="meta-sub">CDP/Context 捕获</div>
          </div>
          <div class="overview-box">
            <div class="label">Verification Status</div>
            <div class="value" style="color:{('var(--success)' if fail_count==0 else 'var(--danger)')}">{pass_count}/{total_goals}</div>
            <div class="meta-sub">{fail_count} 个未通过目标</div>
          </div>
        </div>
      </div>
    </section>

    <!-- Section 2: Goals & Expected Results -->
    <section id="sec-goals" class="vt-card">
      <div class="vt-card-header">
        <h2>测试目标与校验结果 (Goals & Results) <span class="vt-card-count {('pass' if fail_count==0 else 'fail')}">{pass_count}/{total_goals}</span></h2>
        <button class="vt-card-collapse-btn" onclick="toggleCard(this)"><span class="caret">▼</span> 折叠</button>
      </div>
      <div class="vt-card-body no-padding">
        <table class="vt-table">
          <thead>
            <tr>
              <th style="width:70px">ID</th>
              <th>测试目标</th>
              <th>预期结果</th>
              <th>实际结果</th>
              <th style="width:110px">状态</th>
            </tr>
          </thead>
          <tbody>
            {goal_rows}
          </tbody>
        </table>
      </div>
    </section>

    <!-- Section 3: Execution Tree -->
    <section id="sec-tree" class="vt-card">
      <div class="vt-card-header">
        <h2>链路执行树 (Execution Tree)</h2>
        <button class="vt-card-collapse-btn" onclick="toggleCard(this)"><span class="caret">▼</span> 折叠</button>
      </div>
      <div class="vt-card-body">
        <div id="tree">{tree_html}</div>
      </div>
    </section>

    <!-- Section 4: Audit Timeline 线性流水审计（人机核心，完整步骤） -->
    <section id="sec-timeline" class="vt-card">
      <div class="vt-card-header">
        <h2>步骤明细审计流水 (Audit Timeline) <span class="vt-card-count">{len(records)}</span></h2>
        <button class="vt-card-collapse-btn" onclick="toggleCard(this)"><span class="caret">▼</span> 折叠</button>
      </div>
      <div class="timeline-filter-bar">
        <div class="filter-tags">
          <button class="filter-btn active" onclick="filterTimeline('all', this)">全部</button>
          <button class="filter-btn" onclick="filterTimeline('act-click', this)">点击</button>
          <button class="filter-btn" onclick="filterTimeline('act-fill', this)">输入</button>
          <button class="filter-btn" onclick="filterTimeline('dump', this)">提取元素</button>
          <button class="filter-btn" onclick="filterTimeline('verify', this)">目标校验</button>
          <button class="filter-btn" onclick="filterTimeline('js', this)">执行JS</button>
          <button class="filter-btn" onclick="filterTimeline('init', this)">初始化</button>
        </div>
        <input type="text" id="timeline-search" class="search-input" placeholder="搜索步骤详情 / URL / 导航..." oninput="searchTimeline(this.value)">
      </div>
      <div class="vt-card-body no-padding">
        <table class="vt-table" id="timeline-table">
          <thead>
            <tr>
              <th style="width:65px">序号</th>
              <th style="width:120px">归属目标</th>
              <th style="width:140px">页面导航</th>
              <th style="width:110px">操作行为</th>
              <th style="width:140px">目的说明</th>
              <th>详情 / 关联接口</th>
              <th style="width:160px">页面URL</th>
              <th style="width:65px">证据</th>
            </tr>
          </thead>
          <tbody>
            {rows}
          </tbody>
        </table>
      </div>
    </section>

    <section id="sec-routes" class="vt-card">
      <div class="vt-card-header"><h2>页面路由索引</h2></div>
      <div class="vt-card-body">
        <table><thead><tr><th>路由</th><th>操作来源</th><th>操作后</th><th>仅记录页面</th></tr></thead>
        <tbody>{route_rows}</tbody></table>
      </div>
    </section>

    <!-- Section 5: Network Communications 集中网络通讯表格 -->
    <section id="sec-network" class="vt-card">
      <div class="vt-card-header">
        <h2>网络通讯 (Network Communications) <span class="vt-card-count">{len(all_network_apis)}</span></h2>
        <button class="vt-card-collapse-btn" onclick="toggleCard(this)"><span class="caret">▼</span> 折叠</button>
      </div>
      <div class="vt-card-body no-padding">
        <table class="vt-table">
          <thead>
            <tr>
              <th style="width:65px">触发步骤</th>
              <th style="width:65px">时序属性</th>
              <th style="width:65px">方法</th>
              <th>请求URL (点击查看详细报文)</th>
              <th style="width:80px">状态码</th>
              <th style="width:80px">定位</th>
            </tr>
          </thead>
          <tbody>
            {network_rows}
          </tbody>
        </table>
      </div>
    </section>

    <!-- Section 6: Bug Tracker -->
    <section id="sec-bugs" class="vt-card">
      <div class="vt-card-header">
        <h2>缺陷跟踪 (Bug Tracker) <span class="vt-card-count {('fail' if len(bugs)>0 else 'pass')}">{len(bugs)}</span></h2>
        <button class="vt-card-collapse-btn" onclick="toggleCard(this)"><span class="caret">▼</span> 折叠</button>
      </div>
      <div class="vt-card-body no-padding">
        <table class="vt-table">
          <thead>
            <tr>
              <th style="width:70px">编号</th>
              <th>关联测试目标</th>
              <th>预期结果</th>
              <th>实际失败现象</th>
            </tr>
          </thead>
          <tbody>
            {bug_rows}
          </tbody>
        </table>
      </div>
    </section>

    <!-- Section 7: Sediments -->
    <section id="sec-sediments" class="vt-card">
      <div class="vt-card-header">
        <h2>经验知识沉淀 (Sedimented Knowledge) <span class="vt-card-count">{len(sediments)}</span></h2>
        <button class="vt-card-collapse-btn" onclick="toggleCard(this)"><span class="caret">▼</span> 折叠</button>
      </div>
      <div class="vt-card-body no-padding">
        <table class="vt-table">
          <thead>
            <tr>
              <th style="width:160px">经验标题</th>
              <th>触发特征 / 现象</th>
              <th>解法方案</th>
              <th style="width:200px">沉淀卡片文件</th>
            </tr>
          </thead>
          <tbody>
            {sed_rows}
          </tbody>
        </table>
      </div>
    </section>

    <!-- Section 8: Attachments -->
    <section id="sec-attach" class="vt-card">
      <div class="vt-card-header">
        <h2>测试附件 (Attachments) <span class="vt-card-count">{len(attachments)}</span></h2>
        <button class="vt-card-collapse-btn" onclick="toggleCard(this)"><span class="caret">▼</span> 折叠</button>
      </div>
      <div class="vt-card-body no-padding">
        <table class="vt-table">
          <thead>
            <tr>
              <th>文件名称</th>
              <th style="width:120px">文件大小</th>
              <th style="width:80px">操作</th>
            </tr>
          </thead>
          <tbody>
            {attach_rows}
          </tbody>
        </table>
      </div>
    </section>

  </main>
</div>

<!-- 回到顶部悬浮球 -->
<button id="back-top" onclick="window.scrollTo({{top:0,behavior:'smooth'}})" title="回到顶部">↑</button>

<!-- 机器友好数据注入点 -->
<script type="application/json" id="__REPORT_DATA__">
{machine_json}
</script>

<script>
// 卡片折叠/展开
function toggleCard(btn) {{
  var card = btn.closest('.vt-card');
  card.classList.toggle('is-collapsed');
  var caret = btn.querySelector('.caret');
  if (card.classList.contains('is-collapsed')) {{
    btn.innerHTML = '<span class="caret">◀</span> 展开';
  }} else {{
    btn.innerHTML = '<span class="caret">▼</span> 折叠';
  }}
}}

// 树状执行图节点折叠
function toggle(el) {{
  var li = el.parentElement;
  li.classList.toggle('collapsed');
}}

// 树节点跳至流水步骤高亮
function jumpToRow(seq) {{
  var row = document.getElementById('row-' + seq);
  if (row) {{
    var card = document.getElementById('sec-timeline');
    if (card.classList.contains('is-collapsed')) {{
      var toggleButton = card.querySelector('.vt-collapse-btn');
      if (toggleButton) toggleButton.click();
      else card.classList.remove('is-collapsed');
    }}
    if (row.style.display === 'none') {{
      var search = document.getElementById('timeline-search');
      if (search) search.value = '';
      currentKeyword = '';
      filterTimeline('all', card.querySelector('.filter-btn'));
    }}
    row.scrollIntoView({{behavior:'smooth', block:'center'}});
    row.style.transition = 'background .6s';
    row.style.background = '#fef08a';
    setTimeout(function(){{ row.style.background = ''; }}, 1500);
  }}
}}

// 步骤流水按行为类型过滤
var currentFilter = 'all';
var currentKeyword = '';
function filterTimeline(action, btn) {{
  currentFilter = action;
  var btns = document.querySelectorAll('.filter-btn');
  btns.forEach(function(b){{ b.classList.remove('active'); }});
  btn.classList.add('active');
  applyTimelineFilters();
}}
function searchTimeline(val) {{
  currentKeyword = (val || '').trim().toLowerCase();
  applyTimelineFilters();
}}
function applyTimelineFilters() {{
  var rows = document.querySelectorAll('#timeline-table tbody tr');
  rows.forEach(function(r){{
    var act = r.getAttribute('data-action') || '';
    var text = r.innerText.toLowerCase();
    var matchAct = (currentFilter === 'all') || (act === currentFilter);
    var matchKw = !currentKeyword || text.includes(currentKeyword);
    r.style.display = (matchAct && matchKw) ? '' : 'none';
  }});
}}

function setActiveNav(targetId) {{
  document.querySelectorAll('.vt-sidebar .vt-nav-item').forEach(function(item){{
    item.classList.toggle('active', item.getAttribute('data-target') === targetId);
  }});
}}

var isClickScrolling = false;
var scrollLockTimer = null;

function updateScrollspy() {{
  if (isClickScrolling) return;
  var cards = Array.from(document.querySelectorAll('.vt-content section'));
  if (!cards.length) return;

  var topbarOffset = 76;
  var bestCard = null;
  var maxScore = -999999;

  cards.forEach(function(card){{
    var rect = card.getBoundingClientRect();
    if (rect.bottom <= topbarOffset || rect.top >= window.innerHeight) return;
    
    // 如果卡片顶部恰好对齐在阅读视口起始区 (topbarOffset 附近)，给予极高优先级
    var isTopAligned = (rect.top >= topbarOffset - 15 && rect.top <= topbarOffset + 120);
    var visibleTop = Math.max(rect.top, topbarOffset);
    var visibleBottom = Math.min(rect.bottom, window.innerHeight);
    var visibleHeight = Math.max(0, visibleBottom - visibleTop);
    var distFromTop = Math.abs(rect.top - topbarOffset);
    
    var score = visibleHeight * 2 - distFromTop;
    if (isTopAligned) score += 10000;

    if (score > maxScore) {{
      maxScore = score;
      bestCard = card;
    }}
  }});

  if (bestCard) {{
    setActiveNav(bestCard.id);
  }} else {{
    var scrollPos = window.scrollY + 120;
    var currentId = cards[0].id;
    cards.forEach(function(card){{
      if (card.offsetTop <= scrollPos) currentId = card.id;
    }});
    setActiveNav(currentId);
  }}
}}

// 仅当用户发生主动交互（鼠标滚轮 / 触摸拖动 / 键盘按键）时才解除点击滚动锁
function onUserManualScroll() {{
  if (isClickScrolling) {{
    isClickScrolling = false;
    if (scrollLockTimer) clearTimeout(scrollLockTimer);
    updateScrollspy();
  }}
}}
window.addEventListener('wheel', onUserManualScroll, {{ passive: true }});
window.addEventListener('touchmove', onUserManualScroll, {{ passive: true }});
window.addEventListener('keydown', function(e){{
  if (['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' '].includes(e.key)) {{
    onUserManualScroll();
  }}
}}, {{ passive: true }});

document.querySelectorAll('.vt-sidebar .vt-nav-item').forEach(function(item){{
  item.addEventListener('click', function(event){{
    event.preventDefault();
    var targetId = item.getAttribute('data-target');
    setActiveNav(targetId);

    isClickScrolling = true;
    if (scrollLockTimer) clearTimeout(scrollLockTimer);

    var target = document.getElementById(targetId);
    if (target) {{
      target.scrollIntoView({{behavior:'smooth', block:'start'}});
    }}

    // 留出平滑滚动动画缓冲时间 (600ms)，结束后自动校验目标项并锁定
    scrollLockTimer = setTimeout(function(){{
      isClickScrolling = false;
      setActiveNav(targetId);
    }}, 600);
  }});
}});

window.addEventListener('scroll', function() {{
  var bt = document.getElementById('back-top');
  if (bt) bt.style.display = (window.scrollY > 300) ? 'block' : 'none';
  if (!isClickScrolling) updateScrollspy();
}});
window.addEventListener('resize', updateScrollspy);
updateScrollspy();
</script>
</body>
</html>"""
    api_json = json.dumps(api_data, ensure_ascii=False).replace("</", "<" + chr(92) + "/")
    html = html.replace("</body>", MODAL_TEMPLATE.replace("__API_JSON__", api_json) + chr(10) + "</body>")
    return html


MODAL_TEMPLATE = """<div id="api-modal" style="display:none" onclick="if(event.target===this){this.style.display='none';document.body.classList.remove('modal-open');}">
<div class="am-panel">
<div class="am-head">
  <div class="am-head-left"><span class="am-method" id="am-method"></span><span class="am-title" id="am-title"></span></div>
  <div class="am-head-right"><span class="am-status" id="am-status"></span><span class="am-close" onclick="document.getElementById('api-modal').style.display='none';document.body.classList.remove('modal-open');">✕</span></div>
</div>
<div class="am-body">
  <div class="am-url" id="am-url"></div>
  <div class="am-sec">请求信息</div>
  <div class="am-sub">curl（可复制）</div><pre class="am-pre" id="am-curl"></pre>
  <div class="am-sub">路径</div><div class="am-path" id="am-path"></div>
  <div class="am-sub">Query 参数</div><table class="am-table" id="am-query"></table>
  <div class="am-sub">Body 参数（原始）</div><pre class="am-pre" id="am-body"></pre>
  <div class="am-sub" id="am-req-file-sub" style="display:none">完整请求体存档</div><div id="am-req-file" style="margin:2px 0 10px"></div>
  <div class="am-sub">请求头</div><table class="am-table" id="am-req-headers"></table>
  <div class="am-sec">响应信息</div>
  <div class="am-sub">响应头</div><table class="am-table" id="am-resp-headers"></table>
  <div class="am-sub">响应体</div><pre class="am-pre" id="am-resp-body"></pre>
  <div class="am-sub" id="am-resp-file-sub" style="display:none">完整响应体存档</div><div id="am-resp-file" style="margin:2px 0 10px"></div>
</div>
</div></div>
<script>
window.__API_DATA = __API_JSON__;
function amEsc(s){return String(s==null?"":s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");}
function amTrimLeading(s){if(s==null)return "";return String(s).replace(/^[\\r\\n\\s]+/, "");}
function amPretty(t){if(t==null||t==="")return "（响应体内容为空）";var s=amTrimLeading(t);try{var o=JSON.parse(s);return JSON.stringify(o,null,2);}catch(e){return s||"（响应体内容为空）";}}
function amFillTable(id,obj){var el=document.getElementById(id);var ks=Object.keys(obj||{});if(!ks.length){el.innerHTML='<tr><td colspan="2">（无）</td></tr>';return;}el.innerHTML=ks.map(function(k){return '<tr><td class="am-k">'+amEsc(k)+'</td><td>'+amEsc(obj[k])+'</td></tr>';}).join("");}
function amBuildCurl(a){var c="curl -X "+a.method+" '"+a.url+"'";var h=a.req_headers||{};for(var k in h){c+=" -H '"+k+": "+String(h[k]).replace(/'/g,"'\\''")+"'";}if(a.params){c+=" --data-raw '"+String(a.params).replace(/'/g,"'\\''")+"'";}return c;}
function showApiModal(seq,idx){var a=(window.__API_DATA[String(seq)]||[])[idx];if(!a)return;
document.getElementById("am-method").textContent=a.method;
document.getElementById("am-title").textContent=a.url;
var st=document.getElementById("am-status");st.textContent="HTTP "+a.status;st.className="am-status"+(a.status>=200&&a.status<400?"":" err");
document.getElementById("am-url").textContent=a.url;
amFillTable("am-req-headers",a.req_headers);
var rows="";try{var u=new URL(a.url);document.getElementById("am-path").textContent=u.pathname;u.searchParams.forEach(function(v,k){rows+='<tr><td class="am-k">'+amEsc(k)+'</td><td>'+amEsc(v)+'</td></tr>';});}catch(e){document.getElementById("am-path").textContent=a.url;}
document.getElementById("am-query").innerHTML=rows||'<tr><td colspan="2">（无）</td></tr>';
document.getElementById("am-body").textContent=amPretty(a.params);
amFillTable("am-resp-headers",a.resp_headers);
document.getElementById("am-resp-body").textContent=amPretty(a.response);
document.getElementById("am-curl").textContent=amBuildCurl(a);
var rf=document.getElementById("am-req-file"),rs=document.getElementById("am-req-file-sub");
if(a.req_body_file){rs.style.display="";rf.innerHTML='<a href="../res/'+a.req_body_file+'" target="_blank">📄 查看完整请求体 ('+a.req_body_file+')</a>';}else{rs.style.display="none";rf.innerHTML="";}
var pf=document.getElementById("am-resp-file"),ps=document.getElementById("am-resp-file-sub");
if(a.api_body_file){ps.style.display="";pf.innerHTML='<a href="../res/'+a.api_body_file+'" target="_blank">📄 查看完整响应体 ('+a.api_body_file+')</a>';}else{ps.style.display="none";pf.innerHTML="";}
document.getElementById("api-modal").style.display="flex";document.body.classList.add("modal-open");}

function showApiByUrlAndTs(seq, url, ts){
  var list = window.__API_DATA[String(seq)] || [];
  for(var i=0; i<list.length; i++){
    if(list[i].url === url && (!ts || Math.abs((list[i].ts||0) - ts) < 0.001)){
      showApiModal(seq, i);
      return;
    }
  }
  for(var i=0; i<list.length; i++){
    if(list[i].url === url){
      showApiModal(seq, i);
      return;
    }
  }
}
</script>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate a Web E2E test report")
    parser.add_argument("--session", required=True, help="Session ID")
    parser.add_argument("--out", default=".", help="Report parent directory; defaults to the current directory")
    parser.add_argument("--attach", nargs="*", default=None, help="Files or directories to copy to report/attach/")
    args = parser.parse_args(argv)

    records = load_steps(args.session)
    meta = load_meta(args.session)
    goals = load_goals(args.session)
    sediments = load_wiki_sediments(args.session)
    nodes = build_tree(records, goals)

    # 报告目录结构: <out>/report/{res, attach, html}
    report_root = os.path.join(args.out, "report")
    res_dir = os.path.join(report_root, "res")
    attach_dir = os.path.join(report_root, "attach")
    html_dir = os.path.join(report_root, "html")
    for d in (res_dir, attach_dir, html_dir):
        os.makedirs(d, exist_ok=True)

    # 复制证据到 res/：📷截图 (.png) + 📋元素清单 (.txt)，报告证据列双链接均可打开
    shots_dir = os.path.join(SESSION_BASE_DIR, f"shots_{args.session}")
    copied = 0
    if os.path.isdir(shots_dir):
        for fname in os.listdir(shots_dir):
            if fname.endswith((".png", ".txt")):
                shutil.copy2(os.path.join(shots_dir, fname), os.path.join(res_dir, fname))
                copied += 1

    # 收集测试附件源文件到 attach/
    attachments = collect_attachments(args.attach, attach_dir)

    for rec in records:
        if rec.get("downloads"):
            rec["downloads"] = [resolve_download(args.session, item, os.path.join(report_root, "downloads"))
                                for item in rec["downloads"]]
    audit = build_audit(args.session, records, goals)

    # 写 html
    html_path = os.path.join(html_dir, "report.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(build_html(args.session, meta, records, nodes, goals, attachments, sediments, audit=audit))

    # 写面向开发 LLM 的精简缺陷产物，不改变既有 HTML 结构
    bug_report = build_bug_report(args.session, meta, records, goals, audit=audit)
    bug_json_path, bug_md_path = write_bug_artifacts(report_root, bug_report)
    audit_path = os.path.join(report_root, "llm", "test_audit.json")
    readme_path = os.path.join(report_root, "README.md")
    shutil.copyfile(os.path.join(os.path.dirname(os.path.dirname(__file__)), "references", "report-readme.md"), readme_path)
    with open(audit_path, "w", encoding="utf-8") as f:
        json.dump(audit, f, ensure_ascii=False, indent=2)
    print(f"- Audit JSON: {audit_path}")
    print(f"- Developer LLM guide: {readme_path}")

    print("SUCCESS: Test report generated.")
    print(f"- HTML:     {html_path}")
    print(f"- Evidence files: {copied} -> {res_dir}")
    print(f"- Test attachments: {len(attachments)} -> {attach_dir}")
    print(f"- LLM JSON: {bug_json_path}")
    print(f"- LLM Markdown: {bug_md_path}")
    print("The report is a deliverable and is not removed by cleanup.")


if __name__ == "__main__":
    main()
