# -*- coding: utf-8 -*-
"""
scripts/wiki.py
Agent Wiki 程序性经验记忆（Procedural Memory）：
- fingerprint: 执行 JS 探针，识别页面技术栈指纹（framework/ui_library/micro_front/shadow_dom）
- lookup:     按指纹+项目+关键词检索经验，输出精简避坑 Tips
- write:      写入/更新经验卡片（自动判断 tech_fingerprints vs projects）
- postmortem: 复盘编译，读取 steps.jsonl 评估试错，抽象并写入经验

Wiki 根目录：本脚本所在目录的上级 wiki/（即 skill 目录下 wiki/）
"""
import argparse
import json
import os
import re
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import enc_boot  # 字符编码兼容引导（导入即生效）

# Wiki 根目录：skill 目录下 wiki/
WIKI_ROOT = os.environ.get("WEB_E2E_WIKI_ROOT", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "wiki"))
TECH_DIR = os.path.join(WIKI_ROOT, "tech_fingerprints")
PROJECTS_DIR = os.path.join(WIKI_ROOT, "projects")
INDEX_FILE = os.path.join(WIKI_ROOT, "index.md")
INDEX_JSON = os.path.join(WIKI_ROOT, "index.json")

SESSION_BASE_DIR = os.environ.get("WEB_E2E_SESSION_BASE_DIR", os.path.join(tempfile.gettempdir(), "agent_web_e2e_sessions"))

# ============ 按需检索的上下文预算（防止宽泛关键词全量注入）============
# lookup --keyword 命中后，最多返回 LOOKUP_MAX_CARDS 张卡片、累计不超过 LOOKUP_MAX_CHARS 字符；
# 超出部分只提示省略，不注入正文。避免 "el"/"弹窗" 等宽泛词一次拉入全库正文。
LOOKUP_MAX_CARDS = 3
LOOKUP_MAX_CHARS = 4000
LOOKUP_CARD_CHARS = 1500

# ============ 沉淀判定标准（SEDIMENTATION CRITERIA）============
# 一条候选经验只有同时满足以下全部条件，才值得沉淀进 wiki：
#   1. 试错次数 > 阈值（默认 2）：说明确实踩坑了，不是一次成功
#   2. 非业务 Bug：是操作摩擦/技术机制问题，而非被测系统本身的缺陷
#      （业务 Bug 应走 goal/verify --fail 记录，不沉淀为操作经验）
#   3. 有明确解法：最终找到了可复现的有效操作路径
#   4. 可复用：该经验在同类场景/同技术栈下可再次应用
SEDIMENT_THRESHOLD = 2

# 分类契约：不从正文关键词猜分类，只依据显式写入入口。
# tech_key 与 project 是互斥归属；scope 是持久化的明确分类字段。

def infer_scope(tech_key=None, project=None):
    if tech_key and project:
        return "ambiguous"
    if tech_key:
        return "technical"
    if project:
        return "business"
    return "unknown"


def scope_warnings(scope, related_tech=None, related_project=None):
    warnings = []
    if scope == "technical" and related_project:
        warnings.append("技术卡不应承载项目业务流程；请将业务流程放入 projects 卡片，并通过 related_project 引用")
    if scope == "business" and related_tech is None:
        warnings.append("项目卡如依赖通用控件操作，请通过 related_tech 显式引用技术卡，不要复制技术解法")
    return warnings


def qualifies_for_sediment(retry_count, is_business_bug, has_solution, reusable=True):
    """沉淀判定函数：同时满足全部条件才返回 True。
    - retry_count: 试错次数
    - is_business_bug: 是否为业务 Bug（True 则不沉淀）
    - has_solution: 是否有明确解法
    - reusable: 是否可复用（默认 True）
    """
    if retry_count <= SEDIMENT_THRESHOLD:
        return False, f"试错次数 {retry_count} 未超过阈值 {SEDIMENT_THRESHOLD}"
    if is_business_bug:
        return False, "属于业务 Bug，应走 goal/verify --fail 记录，不沉淀为操作经验"
    if not has_solution:
        return False, "无明确解法，无法沉淀"
    if not reusable:
        return False, "不可复用，无需沉淀"
    return True, "符合沉淀标准"


def _console_reason(reason):
    """Display an English diagnostic without changing strings used in Wiki records."""
    retries = re.fullmatch(r"试错次数 (\d+) 未超过阈值 (\d+)", reason)
    if retries:
        return f"Retry count {retries[1]} did not exceed threshold {retries[2]}."
    return {
        "属于业务 Bug，应走 goal/verify --fail 记录，不沉淀为操作经验":
            "This is a business bug. Record it with goal/verify --fail instead.",
        "无明确解法，无法沉淀": "No confirmed solution was provided.",
        "不可复用，无需沉淀": "This finding is not reusable.",
        "技术卡不应承载项目业务流程；请将业务流程放入 projects 卡片，并通过 related_project 引用":
            "Keep business flows in project cards and reference them with related_project.",
        "项目卡如依赖通用控件操作，请通过 related_tech 显式引用技术卡，不要复制技术解法":
            "Reference shared control techniques with related_tech instead of copying their solutions.",
    }.get(reason, reason)


def get_draft_file(session_id):
    """候选经验暂存文件（scratchpad），任务结束时统一 commit"""
    return os.path.join(SESSION_BASE_DIR, f"{session_id}.wiki_draft.json")


def load_drafts(session_id):
    """读取候选经验暂存列表"""
    draft_file = get_draft_file(session_id)
    if os.path.exists(draft_file):
        try:
            with open(draft_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []


def save_drafts(session_id, drafts):
    """保存候选经验暂存列表"""
    with open(get_draft_file(session_id), "w", encoding="utf-8") as f:
        json.dump(drafts, f, ensure_ascii=False, indent=2)


def note(session_id, title, symptom, solution, project=None, tech_key=None,
         root_cause="", tags="", retry_count=0, is_business_bug=False,
         related_tech="", related_project=""):
    """测试过程中发现候选经验，先暂存到 scratchpad（{session}.wiki_draft.json）。
    不立即写入 wiki，任务结束时统一 commit。
    暂存时即用判定标准过滤：不符合标准的直接提示不沉淀。"""
    ok, reason = qualifies_for_sediment(retry_count, is_business_bug, bool(solution))
    if not ok:
        print("WARN: This finding does not meet the criteria for a Wiki draft.")
        print(f"  Reason: {_console_reason(reason)}")
        print("  Record business bugs with goal/verify --fail. If more attempts are needed, continue observing.")
        return None

    scope = infer_scope(tech_key, project)
    if scope == "ambiguous":
        print("WARN: Provide either tech_key or project, not both. No draft saved.")
        return None
    if scope == "unknown":
        print("WARN: Specify tech_key for a technical card or project for a project card. No draft saved.")
        return None
    warnings = scope_warnings(scope, related_tech, related_project)
    for warning in warnings:
        print(f"WARN: {_console_reason(warning)}")

    drafts = load_drafts(session_id)
    draft = {
        "title": title,
        "symptom": symptom,
        "solution": solution,
        "project": project,
        "tech_key": tech_key,
        "root_cause": root_cause,
        "tags": tags,
        "scope": scope,
        "related_tech": related_tech,
        "related_project": related_project,
        "retry_count": retry_count,
        "ts": time.time(),
    }
    drafts.append(draft)
    save_drafts(session_id, drafts)
    print(f"SUCCESS: Saved a Wiki draft ({len(drafts)} drafts).")
    print(f"  {title}")
    print("  Use wiki commit at the end of the session to write drafts and update the index.")
    return draft

# 技术栈指纹探针 JS
FINGERPRINT_JS = r"""
() => {
    const fp = {
        framework: 'unknown',
        ui_library: 'unknown',
        is_micro_front: false,
        has_shadow_dom: false,
        title: document.title || '',
        meta_app: (document.querySelector('meta[name="application-name"]') || {}).content || '',
        breadcrumb: '',
        h1: (document.querySelector('h1') || {}).innerText || '',
        path: location.pathname || ''
    };
    // framework
    if (window.__VUE__ || document.querySelector('[data-v-]')) fp.framework = 'vue';
    else if (document.querySelector('#root, [data-reactroot]')) fp.framework = 'react';
    else if (window.angular || document.querySelector('[ng-app], [ng-controller]')) fp.framework = 'angular';
    else if (window.__NUXT__ || document.querySelector('#__nuxt')) fp.framework = 'nuxt';
    else if (window.__NEXT_DATA__) fp.framework = 'next';
    // ui_library
    if (document.querySelector('.el-button, .el-input, .el-select')) fp.ui_library = 'element-plus';
    else if (document.querySelector('.ant-btn, .ant-input, .ant-select')) fp.ui_library = 'ant-design';
    else if (document.querySelector('.ivu-btn, .ivu-input')) fp.ui_library = 'iview';
    else if (document.querySelector('.el-button')) fp.ui_library = 'element-ui';
    // micro frontend
    if (window.__POWERED_BY_QIANKUN__ || window.__MICRO_APP_NAME__ || document.querySelector('micro-app, qiankun-head')) fp.is_micro_front = true;
    // shadow dom
    fp.has_shadow_dom = !!document.querySelector('*')?.shadowRoot;
    // breadcrumb
    const bc = document.querySelector('.el-breadcrumb, .ant-breadcrumb, .breadcrumb, nav[aria-label="breadcrumb"]');
    if (bc) fp.breadcrumb = bc.innerText.replace(/\s+/g, ' ').trim().slice(0, 80);
    return fp;
}
"""


def ensure_wiki_dirs():
    for d in (WIKI_ROOT, TECH_DIR, PROJECTS_DIR):
        os.makedirs(d, exist_ok=True)


def slugify(name):
    """将名称转为安全的文件名片段（英文统一小写，避免项目目录大小写不一致导致查不到）"""
    return re.sub(r"[^\w\u4e00-\u9fff-]+", "_", name).strip("_").lower()


def get_session_port(session_id):
    meta_file = os.path.join(SESSION_BASE_DIR, f"{session_id}.json")
    if not os.path.exists(meta_file):
        raise RuntimeError(f"Session [{session_id}] does not exist. Run init first.")
    with open(meta_file, "r", encoding="utf-8") as f:
        return json.load(f)["port"]


def run_fingerprint(session_id, tab=None, fallback_unknown=False):
    """连接会话页面执行 JS 探针，返回技术栈指纹 dict。
    探针前先等待页面加载稳定（readyState=complete 且资源 500ms 无新增，最多 4s），
    避免在白板/半加载页面上探测出错误指纹。
    fallback_unknown=True 时连接失败不报错，返回 unknown 指纹（供离线检索场景）。"""
    from playwright.sync_api import sync_playwright
    port = get_session_port(session_id)
    try:
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            ctx = browser.contexts[0]
            # 选择目标页：优先 tab 句柄，否则取第一个受信页
            pages = ctx.pages
            if tab:
                idx = int(tab.replace("tab_", ""))
                page = pages[idx]
            else:
                page = pages[0]
            # 稳定等待：起始页加载完成稳定后再执行探针（probe 时机关键约束）
            try:
                page.evaluate(
                    r"""(maxMs) => {
                        return new Promise((resolve) => {
                            const start = performance.now();
                            let lastCount = -1, lastChange = performance.now();
                            const tick = () => {
                                const ready = document.readyState === 'complete';
                                let count = 0;
                                try { count = performance.getEntriesByType('resource').length; } catch(e) {}
                                if (count !== lastCount) { lastCount = count; lastChange = performance.now(); }
                                if ((ready && performance.now() - lastChange > 500) || performance.now() - start > maxMs) {
                                    resolve(ready ? 'stable' : 'timeout');
                                    return;
                                }
                                // 后台标签页 rAF 暂停会永久挂起，改 setTimeout 轮询
                                setTimeout(tick, 120);
                            };
                            tick();
                        });
                    }""", 4000)
            except Exception:
                try:
                    page.wait_for_load_state("networkidle", timeout=4000)
                except Exception:
                    pass
            fp = page.evaluate(FINGERPRINT_JS)
            browser.close()
    except Exception:
        if fallback_unknown:
            return {"framework": "unknown", "ui_library": "unknown", "is_micro_front": False, "has_shadow_dom": False, "title": "", "meta_app": "", "breadcrumb": "", "h1": "", "path": ""}
        raise
    return fp


def fingerprint_to_tech_key(fp):
    """根据指纹映射到 tech_fingerprints 下的**小类子目录名**（如 ui_element_plus/arch_micro_frontend），
    同时用作卡片的 front-matter framework 标记。"""
    keys = []
    ui = fp.get("ui_library", "unknown")
    if ui == "element-plus":
        keys.append("ui_element_plus")
    elif ui == "ant-design":
        keys.append("ui_ant_design")
    elif ui == "element-ui":
        keys.append("ui_element_plus")
    if fp.get("is_micro_front"):
        keys.append("arch_micro_frontend")
    if fp.get("has_shadow_dom"):
        keys.append("arch_shadow_dom")
    return keys


def read_md(path):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    return ""


def scan_wiki():
    """扫描 wiki 目录，返回结构化索引：
    {tech: [{name, path, rel, symptom, meta}], projects: {proj: [{name, path, rel, symptom, meta}]}}
    meta 为 YAML 头解析出的完整元数据。
    层级：大类目录 → 小类子目录 → 卡片：
      tech_fingerprints/<tech_key>/*.md （递归扫描，兼容旧平铺）
      projects/<系统>/flows/*.md
    """
    ensure_wiki_dirs()
    tech = []
    projects = {}
    # tech_fingerprints：递归扫描（小类子目录 = tech_key，兼容旧平铺卡片）
    if os.path.isdir(TECH_DIR):
        for root, _dirs, files in os.walk(TECH_DIR):
            for fn in sorted(files):
                if not fn.endswith(".md"):
                    continue
                path = os.path.join(root, fn)
                rel = os.path.relpath(path, WIKI_ROOT).replace("\\", "/")
                content = read_md(path)
                meta = _parse_frontmatter(content)
                tech.append({"name": fn[:-3], "path": path, "rel": rel, "symptom": meta.get("symptom", ""), "meta": meta})
    # projects
    if os.path.isdir(PROJECTS_DIR):
        for proj in sorted(os.listdir(PROJECTS_DIR)):
            flows_dir = os.path.join(PROJECTS_DIR, proj, "flows")
            if os.path.isdir(flows_dir):
                items = []
                for fn in sorted(os.listdir(flows_dir)):
                    if fn.endswith(".md"):
                        path = os.path.join(flows_dir, fn)
                        rel = os.path.relpath(path, WIKI_ROOT).replace("\\", "/")
                        content = read_md(path)
                        meta = _parse_frontmatter(content)
                        items.append({"name": fn[:-3], "path": path, "rel": rel, "symptom": meta.get("symptom", ""), "meta": meta})
                if items:
                    projects[proj] = items
    return {"tech": tech, "projects": projects}


def _parse_frontmatter(content):
    """解析 YAML front-matter 为 dict（简单解析，支持 key: value）。
    - 兼容 CRLF（\r\n）：值末尾残留 \r 会被 strip 掉；
    - keywords/tags/[列表] 解析为 list（供结构化索引过滤）；
    - confidence/数值字段解析为 float；
    - 值两侧引号自动去除。"""
    meta = {}
    m = re.match(r"^---\s*\r?\n(.*?)\r?\n---", content, re.DOTALL)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                key, _, val = line.partition(":")
                key = key.strip()
                val = val.strip().strip("\r").strip()
                # 去除值两侧成对引号
                if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                    val = val[1:-1].strip()
                # [a, b, c] 列表 → list
                if val.startswith("[") and val.endswith("]"):
                    inner = val[1:-1].strip()
                    val = [x.strip().strip('"').strip("'") for x in inner.split(",") if x.strip()] if inner else []
                # 数值字段
                elif key in ("confidence",):
                    try:
                        val = float(val)
                    except (ValueError, TypeError):
                        pass
                elif key in ("revision", "verification_count"):
                    try:
                        val = int(val)
                    except (ValueError, TypeError):
                        pass
                meta[key] = val
    return meta


def _extract_symptom(content):
    """从经验卡片提取 symptom 字段（front-matter）"""
    m = re.search(r"^symptom:\s*(.+)$", content, re.MULTILINE)
    return m.group(1).strip() if m else ""


def _as_list(val):
    """front-matter 列表字段归一化为 list（兼容 '[a, b]' 解析后的 list 与 'a, b' 字符串）。"""
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    if isinstance(val, str):
        s = val.strip()
        if s.startswith("[") and s.endswith("]"):
            s = s[1:-1]
        return [x.strip().strip('"').strip("'") for x in re.split(r"[,，]", s) if x.strip()]
    return [str(val)] if val not in (None, "") else []


def _as_float(val, default=0.9):
    """置信度归一化为 float；None/空串/非法值回落 default。"""
    if val is None or val == "":
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _is_deprecated(meta):
    """失效判定：front-matter deprecated 为真，或 confidence <= 0.3（兼容历史无标记卡片）。
    仅依据元数据判定，使索引与检索无需再扫描正文即可识别降权经验。"""
    dep = str(meta.get("deprecated", "")).strip().lower()
    if dep in ("true", "yes", "1"):
        return True
    conf = meta.get("confidence", None)
    if conf is not None and _as_float(conf, 1.0) <= 0.3:
        return True
    return False


def _sub_category(rel_path):
    """从相对路径提取**小类**目录名（三层规范的第二层）。
    tech_fingerprints/<小类>/<卡片>.md → <小类>；旧平铺卡片 → (旧平铺·未分小类)。"""
    parts = str(rel_path).replace("\\", "/").split("/")
    if len(parts) >= 3:
        return parts[-2]
    return "(旧平铺·未分小类)"


def build_index():
    """生成全局索引：index.json（高效结构化索引）+ index.md（人类可读表格）。
    index.json 供 lookup/search 快速查询，避免全文扫描。
    字段完整覆盖三层规范与生命周期：category（小类）、keywords/tags、confidence、deprecated。"""
    ensure_wiki_dirs()
    data = scan_wiki()

    # 生成 index.json（结构化索引，含生命周期与轻量关系证据）
    related_map = _build_related_map(_card_meta_index())

    def enrich(item):
        meta = item["meta"]
        deprecated = _is_deprecated(meta)
        rel = item["rel"]
        relations = []
        for relation in related_map.get(rel, []):
            card = relation["card"]
            relations.append({
                "rel": card["rel"],
                "type": relation.get("type", "related"),
                "score": relation.get("score", 0),
                "evidence": relation.get("evidence", []),
            })
        lifecycle = meta.get("lifecycle") or ("deprecated" if deprecated else "active")
        scope = meta.get("scope") or ("technical" if rel.startswith("tech_fingerprints/") else "business")
        search_text = " ".join([
            item["name"], item.get("symptom", ""),
            " ".join(_as_list(meta.get("keywords", []))),
            " ".join(_as_list(meta.get("tags", []))),
            str(meta.get("target", "")), str(meta.get("framework", "")),
            str(meta.get("system", "")), str(item["rel"]),
        ])
        return {
            "scope": scope,
            "lifecycle": lifecycle,
            "revision": int(meta.get("revision", 0) or 0),
            "verification_count": int(meta.get("verification_count", 0) or 0),
            "deprecation_reason": meta.get("deprecation_reason", ""),
            "relation_count": len(relations),
            "relations": relations,
            "search_text": search_text,
        }

    index_data = {
        "schema_version": "2.0",
        "model": "lightweight-agent-wiki",
        "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "tech": [],
        "projects": {},
    }
    for t in data["tech"]:
        index_data["tech"].append({
            "id": t["meta"].get("id", ""),
            "name": t["name"],
            "type": "tech",
            "category": _sub_category(t["rel"]),
            "path": t["meta"].get("path") or t["rel"],
            "rel": t["rel"],
            "symptom": t["symptom"],
            "target": t["meta"].get("target", ""),
            "keywords": _as_list(t["meta"].get("keywords", [])),
            "tags": _as_list(t["meta"].get("tags", [])),
            "framework": t["meta"].get("framework", ""),
            "system": t["meta"].get("system", "generic"),
            "confidence": _as_float(t["meta"].get("confidence", 0.9)),
            "deprecated": _is_deprecated(t["meta"]),
            "updated": t["meta"].get("updated", ""),
            "last_verified": t["meta"].get("last_verified", ""),
            **enrich(t),
        })
    for proj, items in data["projects"].items():
        index_data["projects"][proj] = [{
            "id": it["meta"].get("id", ""),
            "name": it["name"],
            "type": "project",
            "category": f"{proj}/flows",
            "path": it["meta"].get("path", f"projects/{proj}/flows/{it['name']}.md"),
            "rel": it["rel"],
            "symptom": it["symptom"],
            "target": it["meta"].get("target", ""),
            "keywords": _as_list(it["meta"].get("keywords", [])),
            "tags": _as_list(it["meta"].get("tags", [])),
            "framework": it["meta"].get("framework", ""),
            "system": it["meta"].get("system", proj),
            "confidence": _as_float(it["meta"].get("confidence", 0.9)),
            "deprecated": _is_deprecated(it["meta"]),
            "updated": it["meta"].get("updated", ""),
            "last_verified": it["meta"].get("last_verified", ""),
            **enrich(it),
        } for it in items]
    with open(INDEX_JSON, "w", encoding="utf-8") as f:
        json.dump(index_data, f, ensure_ascii=False, indent=2)

    # 生成 index.md（人类可读表格，按「大类 → 小类 → 卡片」三层分组，便于审阅规范合规性）
    dep_n = sum(1 for t in data["tech"] if _is_deprecated(t["meta"])) + \
        sum(1 for items in data["projects"].values() for it in items if _is_deprecated(it["meta"]))
    lines = []
    lines.append("# Agent Wiki 全局索引")
    lines.append("")
    lines.append(f"> 自动生成于 {time.strftime('%Y-%m-%d %H:%M:%S')}｜"
                 f"大类 2（tech_fingerprints / projects）｜"
                 f"技术卡片 {len(data['tech'])} 条｜项目 {len(data['projects'])} 个｜已失效 {dep_n} 条")
    lines.append("")
    lines.append("## 大类一：技术模式（tech_fingerprints）— 按小类（tech_key）分组")
    lines.append("")
    if data["tech"]:
        groups = {}
        for t in data["tech"]:
            groups.setdefault(_sub_category(t["rel"]), []).append(t)
        for cat in sorted(groups):
            lines.append(f"### 小类：{cat}")
            lines.append("")
            lines.append("| 卡片 | 现象 | 置信度 | 状态 | 三层路径（大类/小类/卡片） |")
            lines.append("| --- | --- | --- | --- | --- |")
            for t in groups[cat]:
                conf = _as_float(t["meta"].get("confidence", 0.9))
                dep = "⚠️ 已失效" if _is_deprecated(t["meta"]) else "✅ 有效"
                lines.append(f"| {t['name']} | {t['symptom']} | {conf:.1f} | {dep} | `{t['rel']}` |")
            lines.append("")
    else:
        lines.append("（暂无技术模式经验）")
    lines.append("")
    lines.append("## 大类二：业务项目（projects）— 按系统分组（小类固定为 flows）")
    lines.append("")
    if data["projects"]:
        for proj, items in data["projects"].items():
            lines.append(f"### 小类：{proj}/flows")
            lines.append("")
            lines.append("| 卡片 | 现象 | 置信度 | 状态 | 三层路径（大类/系统/flows/卡片） |")
            lines.append("| --- | --- | --- | --- | --- |")
            for it in items:
                conf = _as_float(it["meta"].get("confidence", 0.9))
                dep = "⚠️ 已失效" if _is_deprecated(it["meta"]) else "✅ 有效"
                lines.append(f"| {it['name']} | {it['symptom']} | {conf:.1f} | {dep} | `projects/{proj}/flows/{it['name']}.md` |")
            lines.append("")
    else:
        lines.append("（暂无项目经验）")
    lines.append("")
    with open(INDEX_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print("SUCCESS: Generated the global Wiki index.")
    print(f"  JSON: {INDEX_JSON}")
    print(f"  MD:   {INDEX_FILE}")
    print(f"  Technical cards: {len(data['tech'])} | Projects: {len(data['projects'])} | Deprecated cards: {dep_n}")
    return INDEX_JSON


def load_index_json():
    """读取 index.json 结构化索引，不存在则返回 None"""
    if os.path.exists(INDEX_JSON):
        try:
            with open(INDEX_JSON, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None
    return None


def _index_hit_score(item, keyword):
    """轻量可解释排序：标题/目标/现象/标签优先，失效与低置信度降权。"""
    kw = keyword.lower()
    name = str(item.get("name", "")).lower()
    symptom = str(item.get("symptom", "")).lower()
    target = str(item.get("target", "")).lower()
    keywords = " ".join(str(x) for x in item.get("keywords", [])).lower()
    tags = " ".join(str(x) for x in item.get("tags", [])).lower()
    score = 0
    if kw in name:
        score += 10
    if kw in target:
        score += 7
    if kw in symptom:
        score += 6
    if kw in keywords:
        score += 5
    if kw in tags:
        score += 4
    if kw in str(item.get("search_text", "")).lower():
        score += 1
    score += min(3, int(item.get("verification_count", 0) or 0))
    score += min(3, int(item.get("confidence", 0.0) * 3))
    if item.get("deprecated") or item.get("lifecycle") == "deprecated":
        score -= 8
    return score


def search(keyword):
    """按关键词检索经验。优先查 index.json 结构化索引（高效），
    索引未命中或不存在时回退全文扫描。"""
    ensure_wiki_dirs()
    if not keyword:
        print("ERROR: search requires --keyword")
        return
    kw = keyword.lower()
    results = []

    # 优先查 index.json（高效，只查元数据）
    index = load_index_json()
    if index:
        for t in index.get("tech", []):
            # 检索面覆盖 keywords 与 tags（tags 此前被索引遗漏，导致按标签检索不命中）
            hay = " ".join(str(t.get(k, "")) for k in ("name", "symptom", "target", "keywords", "tags", "category", "path", "search_text"))
            if kw in hay.lower():
                conf = _as_float(t.get("confidence", 0.9))
                flag = "⚠️[已失效] " if t.get("deprecated") else ""
                results.append({"path": t.get("path", ""),
                                "score": _index_hit_score(t, kw),
                                "snippet": f"{flag}[{t.get('name','')}｜置信度{conf:.1f}] {t.get('symptom','')}"})
        for proj, items in index.get("projects", {}).items():
            for it in items:
                hay = " ".join(str(it.get(k, "")) for k in ("name", "symptom", "target", "keywords", "tags", "category", "path", "search_text"))
                if kw in hay.lower():
                    conf = _as_float(it.get("confidence", 0.9))
                    flag = "⚠️[已失效] " if it.get("deprecated") else ""
                    results.append({"path": it.get("path", ""),
                                    "score": _index_hit_score(it, kw),
                                    "snippet": f"{flag}[{proj}/{it.get('name','')}｜置信度{conf:.1f}] {it.get('symptom','')}"})

    # 索引未命中或不存在时，回退全文扫描
    if not results:
        for root, _, files in os.walk(WIKI_ROOT):
            if "index.md" in files:
                files.remove("index.md")
            for fn in files:
                if fn.endswith(".md"):
                    path = os.path.join(root, fn)
                    content = read_md(path)
                    if kw in content.lower():
                        idx = content.lower().find(kw)
                        snippet = content[max(0, idx-40):idx+80].replace("\n", " ")
                        rel = os.path.relpath(path, WIKI_ROOT)
                        results.append({"path": rel, "snippet": snippet})

    results.sort(key=lambda r: (-r.get("score", 0), r.get("path", "")))
    print(f"=== Search: '{keyword}' ===")
    if results:
        print(f"Found {len(results)} matches:")
        print("")
        for r in results:
            print(f"  [score={r.get('score', 0)}] [{r['path']}]")
            print(f"    {r['snippet']}")
            print("")
    else:
        print("No Wiki cards matched.")


def stats():
    """统计 wiki 规模：卡片数/项目数/技术模式数"""
    ensure_wiki_dirs()
    data = scan_wiki()
    tech_count = len(data["tech"])
    proj_count = len(data["projects"])
    flow_count = sum(len(items) for items in data["projects"].values())
    total = tech_count + flow_count
    print("=== Agent Wiki statistics ===")
    print(f"  Technology patterns (tech_fingerprints): {tech_count}")
    print(f"  Projects (projects): {proj_count}")
    print(f"  Business flows (flows): {flow_count}")
    print(f"  Total Wiki cards: {total}")
    print("")
    if data["tech"]:
        print("  Technology patterns:")
        for t in data["tech"]:
            print(f"    - {t['name']}")
    if data["projects"]:
        print("  Projects:")
        for proj, items in data["projects"].items():
            print(f"    - {proj} ({len(items)} cards)")


# Metadata-only cross-domain review helpers; generated wiki/ cards are not scanned for candidate summaries.
def review_candidates(project, keywords, limit=30):
    from wiki_review import candidate_summaries
    return candidate_summaries(INDEX_JSON, project, keywords, slugify, limit)


def _read_review_candidate(rel_path):
    from wiki_review import indexed_candidate_body
    return indexed_candidate_body(INDEX_JSON, WIKI_ROOT, rel_path)


def record_review(session_id, searches, candidates, outcome, classification, rationale, evidence, update_target=None):
    from wiki_review import record_review as save_review
    return save_review(INDEX_JSON, SESSION_BASE_DIR, session_id, searches, candidates,
                       outcome, classification, rationale, evidence, update_target)


def _kw_hit(t, kw):
    """关键词命中判定：匹配范围 = 标题 + 现象 + keywords/tags + 正文。
    （仅匹配正文会漏掉只出现在 title/tags 中的关键词）"""
    hay = " ".join([
        t["name"],
        t["symptom"],
        " ".join(_as_list(t["meta"].get("keywords", []))),
        " ".join(_as_list(t["meta"].get("tags", []))),
        t["meta"].get("target", ""),
    ])
    return kw in hay.lower() or kw in (t["meta"].get("_content") or read_md(t["path"])).lower()


def _hit_score(t, kw):
    """命中打分：标题/现象/keywords/tags 命中权重高，正文命中权重低。
    用于在多个命中卡片中优先返回最相关者，而非按目录顺序全量输出。"""
    score = 0
    if kw in t["name"].lower():
        score += 5
    if kw in t["symptom"].lower():
        score += 3
    if kw in " ".join(_as_list(t["meta"].get("keywords", []))).lower():
        score += 3
    if kw in " ".join(_as_list(t["meta"].get("tags", []))).lower():
        score += 3
    content = (t["meta"].get("_content") or read_md(t["path"])).lower()
    score += min(content.count(kw), 5)
    return score


def _strip_related(content):
    """剥离『关联经验』章节：该节是给人导航用的双链，对 Agent 解题无价值，
    注入正文时剔除可显著降低 Token（实测每卡省约 40%）。"""
    return re.sub(r"\n### 4\. 关联经验.*?(?=\n### |\Z)", "", content, flags=re.DOTALL)


def _emit_hits(cards, kw, label, budget=None):
    """按打分降序输出命中卡片全文，受 LOOKUP_MAX_CARDS / LOOKUP_MAX_CHARS 双上限约束。
    budget 为跨路径共享的可变字典（技术路+业务路合计不超预算），缺省则新建。"""
    if budget is None:
        budget = {"cards": 0, "chars": 0}
    hits = [(_hit_score(t, kw), t) for t in cards if _kw_hit(t, kw)]
    hits.sort(key=lambda x: (-x[0], x[1]["rel"]))
    if not hits:
        print(f"  No {label} cards matched the keyword.")
        return budget
    for s, t in hits:
        if budget["cards"] >= LOOKUP_MAX_CARDS or budget["chars"] >= LOOKUP_MAX_CHARS:
            print(f"  ... More {label} cards matched. Use a more specific keyword to narrow the results.")
            break
        content = t["meta"].get("_content") or read_md(t["path"])
        snippet = _strip_related(content)[:LOOKUP_CARD_CHARS]
        print(f"--- [{t['rel']}] (score={s}) ---")
        print(snippet)
        # 跨链传递出口：列出该卡的关联经验（双链目标），供 Agent 顺链继续检索
        rels = re.findall(r"- \[\[([^\]]+)\]\]", content[content.find(RELATED_HEADING):] if RELATED_HEADING in content else "")
        if rels:
            print(f"  Related cards (use lookup to follow): {'; '.join(rels[:4])}")
        print("")
        budget["chars"] += len(snippet)
        budget["cards"] += 1
    return budget


def lookup(session_id, project=None, keyword=None, tab=None):
    """按需检索经验：
    - 带 --keyword：精确检索，返回匹配卡片全文（遇到复杂场景时按需查询）
    - 不带 --keyword：只返回相关经验索引标题/现象，不注入全文（轻量定位）
    会话不可用时降级为离线检索（unknown 指纹，仅按关键词扫全库）。"""
    ensure_wiki_dirs()
    try:
        fp = run_fingerprint(session_id, tab)
    except Exception as e:
        print(f"WARN: Session unavailable ({e}). Using offline keyword search.")
        fp = {"framework": "unknown", "ui_library": "unknown"}
    print("=== Technology stack fingerprint ===")
    print(json.dumps(fp, ensure_ascii=False, indent=2))
    print("")

    # 1. 检索池构建：技术路（指纹匹配小类；未匹配/unknown → 全库技术卡兜底）
    #             + 业务路（指定项目；未指定 → 全库业务卡，防漏传 --project）
    tech_keys = fingerprint_to_tech_key(fp)
    wiki_data = scan_wiki()  # 单次扫描，技术路/业务路复用
    all_tech = wiki_data["tech"]
    all_projects = wiki_data["projects"]
    matched_tech = [t for t in all_tech if (t["meta"].get("framework") or "").strip() in tech_keys]
    budget = {"cards": 0, "chars": 0}  # 全局共享预算（卡片数/字符数双上限）
    tech_pool = matched_tech if matched_tech else all_tech
    if project:
        proj_key = slugify(project)
        proj_key = next((k for k in all_projects if k.lower() == proj_key.lower()), proj_key)
        biz_pool = all_projects.get(proj_key, [])
    else:
        biz_pool = [it for items in all_projects.values() for it in items]

    if keyword:
        # 带关键词：技术路+业务路**合并全局打分**，按相关度降序输出（受双上限约束）。
        # 不按路径分段各扣预算——否则偶然命中的低分卡先耗尽预算，
        # 真正相关的高分卡（往往在另一条路径）反被挤出，跨链传递断裂（实测缺陷）。
        print(f"=== Ranked search ({len(tech_pool)} technical and {len(biz_pool)} business cards) ===")
        _emit_hits(tech_pool + biz_pool, keyword.lower(), "matching", budget)
    else:
        # 轻量定位：只返回索引标题/现象（按路径分段，便于浏览）
        print("=== Technical index (tech_fingerprints) ===")
        if matched_tech:
            for t in matched_tech:
                print(f"  [{t['rel']}] {t['symptom']}")
        else:
            print("  No cards matched the detected technology stack.")
        print("=== Business index (projects) ===")
        if project:
            proj_key = slugify(project)
            proj_key = next((k for k in all_projects if k.lower() == proj_key.lower()), proj_key)
            items = all_projects.get(proj_key, [])
            if items:
                for it in items:
                    print(f"  [{proj_key}/{it['name']}] {it['symptom']}")
            else:
                print(f"  Project [{project}] has no Wiki entries yet.")
        else:
            print("  No project specified. Use --project to include a business index.")


def probe(session_id, project=None, tab=None):
    """执行前轻量定位（两步，严格分层加载）：
    ① 起始页加载稳定后执行探针 → 识别计算框架（技术栈指纹）；
    ② 识别到框架后，仅加载**匹配小类（tech_key）的经验索引条目**（标题/现象），
       绝不全量加载：无关小类不加载、卡片正文不注入（正文仅在 lookup --keyword 时按需返回）。
    业务路（--project）同理仅返回该系统的索引条目。"""
    ensure_wiki_dirs()
    try:
        fp = run_fingerprint(session_id, tab)
    except Exception as e:
        print(f"WARN: Session unavailable ({e}). Continuing offline.")
        fp = {"framework": "unknown", "ui_library": "unknown", "is_micro_front": False, "has_shadow_dom": False, "title": "", "meta_app": "", "breadcrumb": "", "h1": "", "path": ""}
    print("=== 1. Detect the technology stack ===")
    print(json.dumps(fp, ensure_ascii=False, indent=2))
    print("")

    # 步骤②：仅加载匹配小类的经验索引（标题/现象），不注入正文。
    # 卡片按 title 一卡一文件，存放在小类子目录 tech_fingerprints/<tech_key>/ 下，
    # 按 front-matter 的 framework 匹配探针识别到的计算框架；未匹配的小类一律不加载。
    tech_keys = fingerprint_to_tech_key(fp)
    print("=== 2. List matching index entries; use lookup --keyword for the full card ===")
    matched = []
    for t in scan_wiki()["tech"]:
        fw = (t["meta"].get("framework") or "").strip()
        if fw and fw in tech_keys:
            matched.append(t)
    if matched:
        # 按小类（framework/tech_key 子目录）分组展示
        by_sub = {}
        for t in matched:
            sub = t["meta"].get("framework") or os.path.basename(os.path.dirname(t["path"]))
            by_sub.setdefault(sub, []).append(t)
        for sub, items in sorted(by_sub.items()):
            print(f"  [Category: {sub}] {len(items)} entries")
            for t in items:
                print(f"    - {t['name']} | {t['symptom']}")
    else:
        print("  No index entries matched the detected framework.")

    # 业务路：仅返回该系统的经验索引条目（非全量）
    print(f"=== Business index ({'projects/' + slugify(project) if project else 'projects'}) ===")
    if project:
        proj_dir = os.path.join(PROJECTS_DIR, slugify(project))
        if os.path.isdir(proj_dir):
            flows_dir = os.path.join(proj_dir, "flows")
            if os.path.isdir(flows_dir):
                for fn in sorted(os.listdir(flows_dir)):
                    if fn.endswith(".md"):
                        content = read_md(os.path.join(flows_dir, fn))
                        symptom = _extract_symptom(content)
                        print(f"  [{project}/{fn}] {symptom}")
            else:
                print(f"  Project [{project}] has no Wiki entries yet.")
        else:
            print(f"  Project [{project}] has no Wiki entries yet.")
    else:
        print("  No project specified. Use --project to include a business index.")

    print("")
    print("These are index entries only. Use lookup --keyword to read individual cards.")


RELATED_HEADING = "### 4. 关联经验"


def _card_meta_index():
    """扫描全库，返回卡片列表 [{rel, meta, name, type}]（供关联计算）。"""
    data = scan_wiki()
    cards = []
    for t in data["tech"]:
        cards.append({"rel": t["rel"], "meta": t["meta"], "name": t["name"], "type": "tech"})
    for proj, items in data["projects"].items():
        for it in items:
            cards.append({"rel": it["rel"], "meta": it["meta"], "name": it["name"], "type": "project"})
    return cards


def _relation_sets(meta):
    tags = {x.lower() for x in _as_list(meta.get("tags", []))}
    keywords = {x.lower() for x in _as_list(meta.get("keywords", []))}
    return tags, keywords


def _relation_type(a_meta, b_meta, a_rel, b_rel):
    """确定性关系类型：同问题优先，其次技术栈/项目/目录关系。"""
    a_tags, a_kw = _relation_sets(a_meta)
    b_tags, b_kw = _relation_sets(b_meta)
    if (a_tags & b_tags) or (a_kw & b_kw):
        return "same_problem"
    if a_meta.get("system") and a_meta.get("system") == b_meta.get("system"):
        return "same_project"
    if a_meta.get("framework") and a_meta.get("framework") == b_meta.get("framework"):
        return "same_framework"
    if _sub_category(a_rel) == _sub_category(b_rel):
        return "same_category"
    return "related"


def _related_score(a_meta, b_meta, a_rel, b_rel):
    """轻量确定性打分：只依据可解释的元数据证据，不做语义模型推断。"""
    score = 0
    if _sub_category(a_rel) == _sub_category(b_rel):
        score += 1
    if a_meta.get("framework") and a_meta.get("framework") == b_meta.get("framework"):
        score += 2
    if a_meta.get("system") and a_meta.get("system") != "generic" and a_meta.get("system") == b_meta.get("system"):
        score += 2
    a_tags, a_kw = _relation_sets(a_meta)
    b_tags, b_kw = _relation_sets(b_meta)
    score += 3 * len(a_tags & b_tags)
    score += 3 * len(a_kw & b_kw)
    if str(a_meta.get("target", "")).strip().lower() == str(b_meta.get("target", "")).strip().lower() \
            and a_meta.get("target"):
        score += 4
    return score


def compute_related(rel_path, meta, cards, limit=8):
    """按 tech_key/tags/keywords 交集计算关联卡片，按分数降序、路径升序，取前 limit 条。"""
    scored = []
    for c in cards:
        if c["rel"] == rel_path:
            continue
        s = _related_score(meta, c["meta"], rel_path, c["rel"])
        if s > 0:
            scored.append((s, c))
    scored.sort(key=lambda x: (-x[0], x[1]["rel"]))
    return [c for _, c in scored[:limit]]


def _render_related(links):
    """渲染带关系类型/证据的 Obsidian 双链，兼容旧 card 结构。"""
    lines = [RELATED_HEADING]
    if links:
        for item in links:
            relation = item if "card" in item else {"card": item, "type": "related", "score": 0, "evidence": []}
            c = relation["card"]
            link = c["rel"][:-3] if c["rel"].endswith(".md") else c["rel"]
            desc = c["meta"].get("symptom", "") or c["name"]
            evidence = ", ".join(relation.get("evidence", [])) or "metadata"
            lines.append(f"- [[{link}]] — [{relation.get('type', 'related')}; score={relation.get('score', 0)}; evidence={evidence}] {desc}")
    else:
        lines.append("- （暂无关联经验）")
    return "\n".join(lines) + "\n"


def _update_related_section(content, links):
    """覆盖式更新『关联经验』章节：存在则替换，不存在则追加到末尾。
    兼容其后紧跟的『### 补充解法』等章节（只替换到下一个 ### 之前）。"""
    new_section = _render_related(links)
    pattern = re.compile(r"### 4\. 关联经验.*?(?=\n### |\Z)", re.DOTALL)
    if pattern.search(content):
        return pattern.sub(new_section.rstrip("\n"), content, count=1)
    return content.rstrip("\n") + "\n\n" + new_section


def _rewrite_related(rel_path, links):
    """把关联双链写回指定卡片（内容无变化则不落盘）。"""
    path = os.path.join(WIKI_ROOT, rel_path)
    content = read_md(path)
    if not content:
        return False
    new_content = _update_related_section(content, links)
    if new_content != content:
        with open(path, "w", encoding="utf-8") as f:
            f.write(new_content)
        return True
    return False


def _build_related_map(cards, limit=8):
    """生成轻量关系图：先取可解释 top-k，再做对称闭包。"""
    by_rel = {c["rel"]: c for c in cards}
    edges = {}
    for c in cards:
        lst = []
        for o in cards:
            if o["rel"] == c["rel"]:
                continue
            score = _related_score(c["meta"], o["meta"], c["rel"], o["rel"])
            if score >= 2:
                evidence = []
                if c["meta"].get("framework") == o["meta"].get("framework") and c["meta"].get("framework"):
                    evidence.append("framework")
                tags, keywords = _relation_sets(c["meta"])
                otags, okeywords = _relation_sets(o["meta"])
                if tags & otags:
                    evidence.append("tags")
                if keywords & okeywords:
                    evidence.append("keywords")
                if c["meta"].get("system") == o["meta"].get("system") and c["meta"].get("system") != "generic":
                    evidence.append("system")
                lst.append({
                    "score": score,
                    "rel": o["rel"],
                    "type": _relation_type(c["meta"], o["meta"], c["rel"], o["rel"]),
                    "evidence": evidence,
                })
        lst.sort(key=lambda x: (-x["score"], x["rel"]))
        edges[c["rel"]] = lst

    selected = {rel: list(items[:limit]) for rel, items in edges.items()}
    selected_sets = {rel: {x["rel"] for x in items} for rel, items in selected.items()}
    # 只对自动推导的对称关系闭包；关系对象保留证据与分数。
    for source, items in list(selected.items()):
        for item in list(items):
            target = item["rel"]
            if source not in selected_sets.get(target, set()):
                reverse = dict(item)
                reverse["rel"] = source
                selected.setdefault(target, []).append(reverse)
                selected_sets.setdefault(target, set()).add(source)

    result = {}
    for rel, items in selected.items():
        items.sort(key=lambda x: (-x["score"], x["rel"]))
        result[rel] = [{"card": by_rel[x["rel"]], "type": x["type"],
                        "score": x["score"], "evidence": x.get("evidence", [])}
                       for x in items if x["rel"] in by_rel]
    return result


def _sync_related(rel_path):
    """为指定卡片生成/更新关联双链，并**双向**更新其关联卡片（追加更新）。"""
    cards = _card_meta_index()
    if not any(c["rel"] == rel_path for c in cards):
        return 0
    links_map = _build_related_map(cards)
    changed = 0
    # 写回自身 + 所有关联卡片（保证双向一致）
    targets = {rel_path}
    for relation in links_map.get(rel_path, []):
        card = relation.get("card", relation)
        targets.add(card["rel"])
    for rel in targets:
        if _rewrite_related(rel, links_map.get(rel, [])):
            changed += 1
    return changed


def relate_all():
    """全量重建所有卡片的『关联经验』双链（覆盖模式，对称闭包），并重建索引。"""
    cards = _card_meta_index()
    links_map = _build_related_map(cards)
    updated = 0
    for c in cards:
        if _rewrite_related(c["rel"], links_map.get(c["rel"], [])):
            updated += 1
    build_index()
    print(f"SUCCESS: Rebuilt bidirectional links for {updated} cards.")
    return updated


def write(session_id, title, symptom, solution, project=None, tech_key=None, root_cause="", tags="",
          related_tech="", related_project="", *, review_decision=None, review_target=None,
          review_classification=None, review_searches=None, review_candidates=None,
          review_rationale=None, review_evidence=None):
    """Persist one Wiki card only after the explicit session review gate passes."""
    from wiki_review import validate_review
    scope = infer_scope(tech_key, project)
    if scope in ("ambiguous", "unknown"):
        raise ValueError("Choose exactly one technical or business Wiki category.")
    if review_classification != scope:
        raise ValueError("Wiki write blocked: reviewed classification does not match the destination scope.")
    validate_review(INDEX_JSON, SESSION_BASE_DIR, session_id, review_decision, review_target,
                    review_classification, review_searches, review_candidates,
                    review_rationale, review_evidence)
    now = time.strftime("%Y-%m-%d")
    for warning in scope_warnings(scope, related_tech, related_project):
        print(f"WARN: {_console_reason(warning)}")

    if tech_key:
        # 技术模式 → tech_fingerprints/<tech_key>/，**一条经验一张卡片**（按 title 命名）。
        # tech_key 作为**小类子目录**（技术栈/架构维度，如 ui_element_plus/arch_micro_frontend），
        # 同时作为 front-matter 的 framework 标记；不作为卡片聚合键 ——
        # 否则同一 UI 框架的无关经验会堆进同一张卡，导致 YAML 头与补充解法主题不符。
        sub = slugify(tech_key)
        sub_dir = os.path.join(TECH_DIR, sub)
        path = os.path.join(sub_dir, f"{slugify(title)}.md")
        kind = f"tech_fingerprints/{sub}"
        rel_path = f"tech_fingerprints/{sub}/{slugify(title)}.md"
        card_type = "tech"
    elif project:
        # 业务项目 → projects/<project>/flows/
        proj_dir = os.path.join(PROJECTS_DIR, slugify(project))
        flows_dir = os.path.join(proj_dir, "flows")
        path = os.path.join(flows_dir, f"{slugify(title)}.md")
        kind = f"projects/{slugify(project)}"
        rel_path = f"projects/{slugify(project)}/flows/{slugify(title)}.md"
        card_type = "project"
    else:
        raise ValueError("Specify either --tech-key or --project")

    if review_decision == "update":
        rel_path = review_target.replace("\\", "/")
        path = os.path.realpath(os.path.join(WIKI_ROOT, rel_path.replace("/", os.sep)))
        root = os.path.realpath(WIKI_ROOT)
        if os.path.commonpath((root, path)) != root or not rel_path.endswith(".md"):
            raise ValueError("Reviewed Wiki update target is outside the Wiki root.")
        kind = os.path.dirname(rel_path)
        card_type = "tech" if scope == "technical" else "project"

    existing = read_md(path)
    if review_decision == "new" and existing:
        raise ValueError("New-card review cannot overwrite an existing destination; review and choose update.")
    if review_decision == "update" and not existing:
        raise ValueError("Reviewed Wiki update target does not exist.")
    if existing:
        # 合并更新：保留旧 front-matter 的 confidence，更新 last_verified，追加新解法
        body = _merge_card(existing, title, symptom, solution, project, tech_key, root_cause, tags, now, rel_path, card_type, scope, related_tech, related_project)
        action = "更新"
    else:
        body = _new_card(title, symptom, solution, project, tech_key, root_cause, tags, now, rel_path, card_type, scope, related_tech, related_project)
        action = "新建"

    if review_decision == "new":
        os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    try:
        os.remove(os.path.join(SESSION_BASE_DIR, f"{session_id}.wiki_review.json"))
    except FileNotFoundError:
        pass
    print(f"SUCCESS: {'Updated' if existing else 'Created'} Wiki card in {kind}")
    print(f"  Path: {path}")

    # 自动关联：按 tech_key/tags/keywords 交集生成双链，并双向更新关联卡片
    try:
        n = _sync_related(rel_path)
        if n:
            print(f"  Synced bidirectional links for {n} cards.")
    except Exception as e:
        print(f"  WARN: Could not generate related links ({e}).")

    # 写入后自动重建全局索引，保证 index.json/index.md 与卡片同步
    # （否则新卡片在 probe/lookup/search 的结构化索引中不可见，直到手动 wiki index）
    try:
        build_index()
        print("  Updated index.json and index.md.")
    except Exception as e:
        print(f"  WARN: Could not rebuild the index ({e}). Run wiki index to retry.")

    # 同步记录到会话临时目录，供报告『本次沉淀经验』章节读取。
    # 按 path 去重：同一卡片文件多次合并时只保留一条记录（solution 拼接），
    # 避免报告重复列出同一文件多条沉淀（实际卡片只有一份）。
    try:
        sed_file = os.path.join(SESSION_BASE_DIR, f"{session_id}.wiki.json")
        sediments = []
        if os.path.exists(sed_file):
            with open(sed_file, "r", encoding="utf-8") as f:
                sediments = json.load(f)
        existed = next((s for s in sediments if s.get("path") == path), None)
        if existed:
            if solution and solution not in existed.get("solution", ""):
                existed["solution"] = (existed.get("solution", "") + "\n---\n" + solution).strip("\n-")
            existed["action"] = action
            existed["ts"] = time.time()
        else:
            sediments.append({
                "title": title,
                "symptom": symptom,
                "solution": solution,
                "path": path,
                "action": action,
                "ts": time.time(),
            })
        with open(sed_file, "w", encoding="utf-8") as f:
            json.dump(sediments, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return path


def _derive_tags(title, symptom, solution, tags=""):
    """自动提取经验卡片的 keywords/tags（避免两字段为空）。
    来源：① 技术词库匹配（中英文） ② 文本中的英文技术词；
    合并人工传入 tags（优先），去重、限量 8 个。"""
    import re
    DICT = [
        # 通用交互/组件
        "登录", "弹窗", "下拉", "级联", "日期选择", "上传", "表格", "分页", "树形",
        "标签页", "Tab", "面包屑", "导航", "抽屉", "悬浮", "滚动", "虚拟列表",
        "验证码", "短信", "扫码", "二维码", "单选", "复选", "开关", "滑块",
        # 技术/架构
        "iframe", "shadow-dom", "shadow", "vue", "react", "angular", "微前端",
        "element-plus", "element-ui", "ant-design", "vant", "token", "sessionstorage",
        "localstorage", "cookie", "白名单", "句柄", "CDP", "截图", "探针", "指纹",
        "审批流", "工作流", "文件预览", "富文本", "图表", "canvas", "websocket",
        "跨页", "多标签", "重定向", "路由", "keep-alive", "懒加载", "懒渲染",
    ]
    text = f"{title} {symptom} {solution}"
    low = text.lower()
    found = []
    # ① 词库匹配（长词优先）
    for kw in sorted(DICT, key=len, reverse=True):
        if kw.lower() in low and kw.lower() not in [f.lower() for f in found]:
            found.append(kw)
    # ② 英文技术词（snake/kebab-case 等）
    for m in re.findall(r"[a-zA-Z][a-zA-Z0-9_-]{3,}", text):
        ml = m.lower()
        if ml not in [f.lower() for f in found] and len(found) < 10:
            found.append(m)
    # 人工 tags 优先置前
    manual = [t.strip() for t in re.split(r"[,，;；\s]+", tags or "") if t.strip()]
    merged = []
    for t in manual + found:
        if t.lower() not in [x.lower() for x in merged]:
            merged.append(t)
        if len(merged) >= 8:
            break
    return merged


def _lifecycle_revision(content):
    meta = _parse_frontmatter(content)
    try:
        return int(meta.get("revision", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _update_lifecycle_section(content, event):
    """追加轻量生命周期记录；不改变 Markdown 卡片的事实正文。"""
    heading = "### 5. 生命周期记录"
    line = f"- {event}"
    pattern = re.compile(r"### 5\. 生命周期记录.*?(?=\n### |\Z)", re.DOTALL)
    match = pattern.search(content)
    if match:
        section = match.group(0).rstrip()
        if line not in section:
            section += "\n" + line
        return content[:match.start()] + section + content[match.end():]
    return content.rstrip("\n") + f"\n\n{heading}\n{line}\n"


def _set_lifecycle_field(content, field, value):
    line = f"{field}: {value}"
    pattern = re.compile(rf"^{re.escape(field)}:.*$", re.MULTILINE)
    if pattern.search(content):
        return pattern.sub(line, content, count=1)
    return content.replace("---\n", f"---\n{line}\n", 1)


def _new_card(title, symptom, solution, project, tech_key, root_cause, tags, now, rel_path, card_type,
              scope="", related_tech="", related_project=""):
    """生成新经验卡片（含完整 YAML 头）。tags 为空则自动提取 keywords/tags。"""
    import hashlib
    card_id = hashlib.md5(rel_path.encode("utf-8")).hexdigest()[:8]
    tag_list = _derive_tags(title, symptom, solution, tags)
    tag_str = ", ".join(tag_list)
    return f"""---
id: {card_id}
type: {card_type}
system: {project or 'generic'}
framework: {tech_key or 'unknown'}
scope: {scope}
related_tech: {related_tech}
related_project: {related_project}
target: {title}
symptom: {symptom}
path: {rel_path}
keywords: [{tag_str}]
confidence: 0.9
lifecycle: active
revision: 1
verification_count: 1
created: {now}
updated: {now}
last_verified: {now}
tags: [{tag_str}]
---

### 1. 现象与误区（Anti-Pattern）
- **现象**：{symptom}

### 2. 根因分析（Root Cause）
{root_cause or '（待补充）'}

### 3. 验证通过的最佳实践（Verified Action）
```python
{solution}
```

### 4. 关联经验
- （可补充 [[tech_fingerprints/xxx]] 双链）
"""


def _merge_card(existing, title, symptom, solution, project, tech_key, root_cause, tags, now, rel_path, card_type,
                scope="", related_tech="", related_project=""):
    """合并更新已有卡片：保留旧 front-matter 的 confidence/created/id，更新 updated/last_verified，
    在『最佳实践』追加新解法（去重），避免盲目覆盖丢失历史经验。
    若旧卡片 keywords/tags 为空，则自动提取回填。"""
    # 分类契约字段：旧卡片兼容推导，新写入明确持久化 scope。
    updated = _set_lifecycle_field(existing, "scope", scope)
    updated = _set_lifecycle_field(updated, "related_tech", related_tech or _parse_frontmatter(updated).get("related_tech", ""))
    updated = _set_lifecycle_field(updated, "related_project", related_project or _parse_frontmatter(updated).get("related_project", ""))

    # 回填空的 keywords/tags
    if re.search(r"^keywords:\s*\[\s*\]\s*$", existing, flags=re.MULTILINE) or "keywords:" not in existing:
        tag_str = ", ".join(_derive_tags(title, symptom, solution, tags))
        if "keywords:" in existing:
            existing = re.sub(r"^keywords:.*$", f"keywords: [{tag_str}]", existing, count=1, flags=re.MULTILINE)
        else:
            existing = existing.replace("---\n", f"---\nkeywords: [{tag_str}]\n", 1)
    if re.search(r"^tags:\s*\[\s*\]\s*$", existing, flags=re.MULTILINE):
        tag_str = ", ".join(_derive_tags(title, symptom, solution, tags))
        existing = re.sub(r"^tags:.*$", f"tags: [{tag_str}]", existing, count=1, flags=re.MULTILINE)
    # 更新版本、验证次数与最近验证时间；保留正文历史，不覆盖旧解法。
    old_meta = _parse_frontmatter(existing)
    old_revision = _lifecycle_revision(existing)
    updated = re.sub(r"^updated:.*$", f"updated: {now}", updated, count=1, flags=re.MULTILINE)
    updated = re.sub(r"^last_verified:.*$", f"last_verified: {now}", updated, count=1, flags=re.MULTILINE)
    updated = _set_lifecycle_field(updated, "revision", old_revision + 1)
    updated = _set_lifecycle_field(updated, "verification_count", int(old_meta.get("verification_count", 0) or 0) + 1)
    # 可逆复活：新解法重新验证后恢复 active，不删除失效历史。
    reactivated = _is_deprecated(old_meta)
    if reactivated:
        updated = re.sub(r"^confidence:\s*[\d.]+$", "confidence: 0.9", updated, count=1, flags=re.MULTILINE)
        updated = _set_lifecycle_field(updated, "deprecated", "false")
        updated = _set_lifecycle_field(updated, "lifecycle", "active")
        updated = _set_lifecycle_field(updated, "deprecation_reason", "")
    # 若旧卡片缺 updated，则插入
    if "updated:" not in updated:
        updated = updated.replace("---\n", f"---\nupdated: {now}\n", 1)
    # 若旧卡片缺 path/type，则补全
    if "path:" not in updated:
        updated = updated.replace("---\n", f"---\npath: {rel_path}\n", 1)
    if "type:" not in updated:
        updated = updated.replace("---\n", f"---\ntype: {card_type}\n", 1)
    # 追加新解法到最佳实践（去重：若已含相同解法则不重复追加）
    if solution and solution not in updated:
        updated += f"\n### 补充解法（{now}）\n```python\n{solution}\n```\n"
    event = f"{now} · {'reactivated' if reactivated else 'verified'} · revision {old_revision + 1}"
    return _update_lifecycle_section(updated, event)


def deprecate(session_id, file, reason="", project=None, tech_key=None):
    """标记经验失效/降权：降低 confidence，防止 Agent 盲目迷信旧 Wiki。
    - file: 经验卡片路径（相对 wiki/ 或绝对路径）
    - reason: 失效原因
    - 若卡片存在，降低其 confidence（如 0.9 -> 0.3），并追加失效标记。"""
    ensure_wiki_dirs()
    now = time.strftime("%Y-%m-%d")

    # 解析卡片路径
    if os.path.isabs(file):
        path = file
    else:
        # 相对 wiki/ 根目录
        path = os.path.join(WIKI_ROOT, file)
    if not os.path.exists(path):
        # 尝试 tech_fingerprints（含小类子目录递归）或 projects 下按名称匹配
        candidates = [
            os.path.join(TECH_DIR, f"{file}.md"),
            os.path.join(TECH_DIR, file),
            os.path.join(PROJECTS_DIR, file),
        ]
        for c in candidates:
            if os.path.exists(c):
                path = c
                break
        else:
            # 递归搜索卡片名匹配（小类子目录结构下 name 不含目录）
            hit = None
            for item in scan_wiki()["tech"]:
                if os.path.basename(item["path"]) in (f"{file}.md", file):
                    hit = item["path"]
                    break
            if hit:
                path = hit
            else:
                print(f"ERROR: Wiki card not found: {file}")
                return None

    content = read_md(path)
    if not content:
        print(f"ERROR: Wiki card is empty: {path}")
        return None

    # 降低 confidence（默认降为 0.3），保留可逆生命周期状态与版本号。
    old_revision = _lifecycle_revision(content)
    updated = re.sub(r"^confidence:\s*[\d.]+$", "confidence: 0.3", content, count=1, flags=re.MULTILINE)
    if "confidence:" not in updated:
        updated = updated.replace("---\n", "---\nconfidence: 0.3\n", 1)
    # 显式写入 deprecated 标记字段 + 刷新 updated，供结构化索引直接读取（无需扫正文）
    if re.search(r"^deprecated:\s*", updated, flags=re.MULTILINE):
        updated = re.sub(r"^deprecated:.*$", "deprecated: true", updated, count=1, flags=re.MULTILINE)
    else:
        updated = updated.replace("---\n", "---\ndeprecated: true\n", 1)
    updated = _set_lifecycle_field(updated, "lifecycle", "deprecated")
    updated = _set_lifecycle_field(updated, "revision", old_revision + 1)
    updated = _set_lifecycle_field(updated, "deprecation_reason", reason or "经验已过时")
    if re.search(r"^updated:\s*", updated, flags=re.MULTILINE):
        updated = re.sub(r"^updated:.*$", f"updated: {now}", updated, count=1, flags=re.MULTILINE)
    else:
        updated = updated.replace("---\n", f"---\nupdated: {now}\n", 1)
    # 追加失效说明（审计痕迹）
    dep_mark = f"\n> ⚠️ **已失效（deprecated）** {now}：{reason or '经验已过时，请勿盲目套用'}\n"
    if "已失效" not in updated:
        updated += dep_mark
    updated = _update_lifecycle_section(updated, f"{now} · deprecated · revision {old_revision + 1} · {reason or '经验已过时'}")

    with open(path, "w", encoding="utf-8") as f:
        f.write(updated)
    print("SUCCESS: Marked Wiki card as deprecated (confidence: 0.3).")
    print(f"  Path: {path}")
    print(f"  Reason: {reason or 'The card is outdated'}")
    # 【索引同步·关键】卡片元数据变更后必须重建全局索引，
    # 否则 index.json/index.md 仍是旧的 confidence=0.9，依赖索引的 search 会继续误信失效经验。
    try:
        build_index()
        print("  Updated index.json and index.md.")
    except Exception as e:
        print(f"  WARN: Could not rebuild the index ({e}). Run wiki index to retry.")
    return path


def commit(session_id, project=None, tech_key=None):
    """Review and summarize drafts without bypassing the per-card persistent write gate."""
    drafts = load_drafts(session_id)
    if not drafts:
        print("No Wiki drafts to review.")
        return 0
    print(f"=== Wiki drafts awaiting indexed review (session={session_id}) ===")
    eligible = 0
    for draft in drafts:
        ok, reason = qualifies_for_sediment(draft.get("retry_count", 0),
                                            draft.get("is_business_bug", False),
                                            bool(draft.get("solution")))
        title = draft.get("title", "")
        if not ok:
            print(f"  Skipped as ineligible: {title} ({_console_reason(reason)})")
            continue
        eligible += 1
        terms = [title, draft.get("symptom", "")]
        if draft.get("tech_key"):
            terms.append(draft["tech_key"])
        project_id = draft.get("project") or project
        if project_id:
            terms.append(project_id)
        print(f"  Candidate #{eligible}: {title}; compare technical and business indexes, then make an explicit new/update decision.")
        print(f"    Review command: wiki review --project {project_id or '<project-id>'} --keyword <specific terms>")
    print(f"{eligible} eligible drafts remain in scratchpad; no Wiki cards were written or cleared.")
    return 0



def postmortem(session_id, project=None, threshold=2, auto_write=False, tech_key=None):
    """复盘编译：读取 steps.jsonl，统计试错次数，输出沉淀建议。
    试错次数达到阈值的重复步骤仅作为候选提示，任何持久化仍须独立完成 Wiki 审阅。"""
    steps_file = os.path.join(SESSION_BASE_DIR, f"{session_id}.steps.jsonl")
    if not os.path.exists(steps_file):
        print("No steps recorded. Skipping postmortem.")
        return
    records = []
    with open(steps_file, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))

    # 统计每个 detail 的出现次数（近似试错次数）
    from collections import Counter
    detail_counts = Counter(r.get("detail", "") for r in records)

    print(f"=== Postmortem (session={session_id}) ===")
    print(f"Total steps: {len(records)}")
    print("")
    print("=== Possible retries (repeated steps at or above the threshold) ===")
    found = False
    for detail, cnt in detail_counts.items():
        if cnt >= threshold and detail:
            found = True
            print(f"  [x{cnt}] {detail[:80]}")
    if not found:
        print("  No repeated steps met the threshold.")

    print("")
    if auto_write:
        print("=== Automatic Wiki persistence disabled: review required ===")
        if found:
            for detail, count in detail_counts.items():
                if count >= threshold and detail:
                    print(f"  Candidate only (not written): {detail[:80]} [retries={count}]")
            print("Review each candidate across technical and business indexes before a new/update decision.")
        else:
            print("No retry candidates found.")
    else:
        print("=== Suggested Wiki entries ===")
        print("If a repeated operation eventually succeeded, record the finding with:")
        project_arg = project or '<project-id>'
        print(f'  python scripts/wiki.py write --session {session_id} --title "<issue>" --symptom "<symptom>" --solution "<solution>" --project "{project_arg}" --review-decision <new|update> ...')
        print("  Or, for a technical finding:")
        print(f'  python scripts/wiki.py write --session {session_id} --title "<issue>" --symptom "<symptom>" --solution "<solution>" --tech-key "ui_element_plus" --review-decision <new|update> ...')


def main():
    parser = argparse.ArgumentParser(description="Agent Wiki: reusable testing knowledge")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # Wiki review and write-decision workflow
    p_review = sub.add_parser("review", help="Compare index summaries across technical and business domains")
    p_review.add_argument("--session", required=True)
    p_review.add_argument("--project", default=None)
    p_review.add_argument("--keyword", nargs="+", required=True)
    p_review.add_argument("--limit", type=int, default=30)
    p_review_body = sub.add_parser("review-body", help="Read one exact indexed candidate body")
    p_review_body.add_argument("--session", required=True)
    p_review_body.add_argument("--file", required=True)
    p_decide = sub.add_parser("review-decision", help="Record an explicit new/update disposition")
    p_decide.add_argument("--session", required=True)
    p_decide.add_argument("--searches", required=True)
    p_decide.add_argument("--candidates-json", required=True)
    p_decide.add_argument("--outcome", choices=("new", "update"), required=True)
    p_decide.add_argument("--classification", choices=("technical", "business"), required=True)
    p_decide.add_argument("--rationale", required=True)
    p_decide.add_argument("--evidence", required=True)
    p_decide.add_argument("--update-target", default=None)

    # fingerprint
    p_fp = sub.add_parser("fingerprint", help="Identify the page's technology stack")
    p_fp.add_argument("--session", required=True)
    p_fp.add_argument("--tab", default=None)

    # lookup
    p_lk = sub.add_parser("lookup", help="Look up Wiki cards on demand")
    p_lk.add_argument("--session", required=True)
    p_lk.add_argument("--project", default=None)
    p_lk.add_argument("--keyword", default=None)
    p_lk.add_argument("--tab", default=None)

    # probe
    p_pb = sub.add_parser("probe", help="List relevant index entries without full card text")
    p_pb.add_argument("--session", required=True)
    p_pb.add_argument("--project", default=None)
    p_pb.add_argument("--tab", default=None)

    # write
    p_wr = sub.add_parser("write", help="Create or update a Wiki card")
    p_wr.add_argument("--session", required=True)
    p_wr.add_argument("--title", required=True)
    p_wr.add_argument("--symptom", required=True)
    p_wr.add_argument("--solution", required=True)
    p_wr.add_argument("--project", default=None)
    p_wr.add_argument("--tech-key", default=None)
    p_wr.add_argument("--root-cause", default="")
    p_wr.add_argument("--tags", default="")
    p_wr.add_argument("--related-tech", default="")
    p_wr.add_argument("--related-project", default="")
    p_wr.add_argument("--review-decision", choices=("new", "update"), required=True)
    p_wr.add_argument("--review-target", default=None)
    p_wr.add_argument("--review-classification", choices=("technical", "business"), required=True)
    p_wr.add_argument("--review-searches", required=True)
    p_wr.add_argument("--review-candidates", required=True)
    p_wr.add_argument("--review-rationale", required=True)
    p_wr.add_argument("--review-evidence", required=True)

    # note
    p_nt = sub.add_parser("note", help="Save a finding as a Wiki draft")
    p_nt.add_argument("--session", required=True)
    p_nt.add_argument("--title", required=True)
    p_nt.add_argument("--symptom", required=True)
    p_nt.add_argument("--solution", required=True)
    p_nt.add_argument("--project", default=None)
    p_nt.add_argument("--tech-key", default=None)
    p_nt.add_argument("--root-cause", default="")
    p_nt.add_argument("--tags", default="")
    p_nt.add_argument("--related-tech", default="")
    p_nt.add_argument("--related-project", default="")
    p_nt.add_argument("--retry-count", type=int, default=0, help="Number of retries")
    p_nt.add_argument("--business-bug", action="store_true", help="Mark as a business bug rather than a reusable finding")

    # commit
    p_cm = sub.add_parser("commit", help="Commit all Wiki drafts")
    p_cm.add_argument("--session", required=True)
    p_cm.add_argument("--project", default=None)
    p_cm.add_argument("--tech-key", default=None)

    # deprecate
    p_dp = sub.add_parser("deprecate", help="Mark a Wiki card as deprecated")
    p_dp.add_argument("--session", required=True)
    p_dp.add_argument("--file", required=True, help="Card path, absolute or relative to wiki/")
    p_dp.add_argument("--reason", default="", help="Reason for deprecation")

    # postmortem
    p_pm = sub.add_parser("postmortem", help="Review repeated steps and suggest Wiki entries")
    p_pm.add_argument("--session", required=True)
    p_pm.add_argument("--project", default=None)
    p_pm.add_argument("--threshold", type=int, default=2)
    p_pm.add_argument("--tech-key", default=None, help="Technology key for automatic writing; defaults to the page fingerprint")
    p_pm.add_argument("--auto-write", action="store_true", help="Save eligible findings automatically")

    # index
    sub.add_parser("index", help="Generate the global index.md")

    # relate
    sub.add_parser("relate", help="Rebuild bidirectional related-card links")

    # search
    p_sr = sub.add_parser("search", help="Search Wiki card contents")
    p_sr.add_argument("--keyword", required=True)

    # stats
    sub.add_parser("stats", help="Show Wiki statistics")

    args = parser.parse_args()

    if args.cmd == "review":
        print(json.dumps(review_candidates(args.project, args.keyword, args.limit), ensure_ascii=False, indent=2))
    elif args.cmd == "review-body":
        print(json.dumps(_read_review_candidate(args.file), ensure_ascii=False, indent=2))
    elif args.cmd == "review-decision":
        try:
            record = record_review(args.session, json.loads(args.searches), json.loads(args.candidates_json),
                                   args.outcome, args.classification, args.rationale, args.evidence, args.update_target)
        except (ValueError, RuntimeError, OSError, TypeError, json.JSONDecodeError) as exc:
            parser.error(str(exc))
        print(json.dumps({"status":"review_recorded", "session_id":record["session_id"],
                          "index_fingerprint":record["index_fingerprint"], "outcome":record["outcome"],
                          "classification":record["classification"], "update_target":record["update_target"]},
                         ensure_ascii=False, indent=2))
    elif args.cmd == "fingerprint":
        fp = run_fingerprint(args.session, args.tab)
        print(json.dumps(fp, ensure_ascii=False, indent=2))
    elif args.cmd == "lookup":
        lookup(args.session, args.project, args.keyword, args.tab)
    elif args.cmd == "probe":
        probe(args.session, args.project, args.tab)
    elif args.cmd == "write":
        write(args.session, args.title, args.symptom, args.solution,
              args.project, args.tech_key, args.root_cause, args.tags,
              args.related_tech, args.related_project, review_decision=args.review_decision,
              review_target=args.review_target, review_classification=args.review_classification,
              review_searches=json.loads(args.review_searches), review_candidates=json.loads(args.review_candidates),
              review_rationale=args.review_rationale, review_evidence=args.review_evidence)
    elif args.cmd == "note":
        note(args.session, args.title, args.symptom, args.solution,
             args.project, args.tech_key, args.root_cause, args.tags,
             args.retry_count, args.business_bug,
             args.related_tech, args.related_project)
    elif args.cmd == "commit":
        commit(args.session, args.project, args.tech_key)
    elif args.cmd == "deprecate":
        deprecate(args.session, args.file, args.reason)
    elif args.cmd == "postmortem":
        postmortem(args.session, args.project, args.threshold, args.auto_write, args.tech_key)
    elif args.cmd == "index":
        build_index()
    elif args.cmd == "relate":
        relate_all()
    elif args.cmd == "search":
        search(args.keyword)
    elif args.cmd == "stats":
        stats()


if __name__ == "__main__":
    main()
