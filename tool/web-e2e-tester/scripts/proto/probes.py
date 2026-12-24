# -*- coding: utf-8 -*-
"""探针片段库（原型模式专属，与测试模式 wiki 零冲突——见 proto-spec.md 第十节）：
- 存储：scripts/proto/probes/（index.json 元数据 + <name>.js 探针代码）
- 原语：save / list / show / load / run
- 沉淀时机：探索中即用即存（LLM 现场探查可复用时沉淀）
- 边界：禁止写入测试模式 wiki 目录；技术栈指纹识别仅只读引用 tech_fingerprints
"""
import json, os, sys, time

PROBES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "probes")
INDEX_FILE = os.path.join(PROBES_DIR, "index.json")

# ---------------- 种子探针（库初始化时写入；均来自真实探索经验） ----------------

SEED_FRAMEWORK_HINTS = r"""
() => {
  const out={schema:'framework-hints/1',authoritative:false,globals:[],resources:[],marker_attributes:[],custom_elements:[],class_tokens:[]};
  const counts={attrs:{},custom:{},classes:{}};
  const markers=['data-v-','data-reactroot','ng-','x-data','x-component','wire:','svelte-'];
  Array.from(document.querySelectorAll('*')).slice(0,8000).forEach(e=>{
    Array.from(e.attributes||[]).forEach(a=>markers.forEach(m=>{if(a.name===m||a.name.indexOf(m)===0)counts.attrs[a.name]=(counts.attrs[a.name]||0)+1;}));
    const tag=e.tagName.toLowerCase();if(tag.indexOf('-')>0)counts.custom[tag]=(counts.custom[tag]||0)+1;
    String(e.className&&e.className.baseVal!==undefined?e.className.baseVal:e.className||'').split(/\\s+/).filter(Boolean).slice(0,12).forEach(c=>counts.classes[c]=(counts.classes[c]||0)+1);
  });
  ['Vue','React','ReactDOM','angular','Svelte','__NEXT_DATA__','__NUXT__','webpackJsonp','__webpack_require__'].forEach(k=>{try{if(typeof window[k]!=='undefined')out.globals.push(k);}catch(_){} });
  out.resources=Array.from(document.querySelectorAll('script[src],link[href]')).slice(0,300).map(e=>e.getAttribute('src')||e.getAttribute('href')).filter(Boolean).map(x=>String(x).split('#')[0].split('?')[0].slice(0,240));
  const top=o=>Object.keys(o).sort((a,b)=>o[b]-o[a]).slice(0,40).map(k=>({token:k,count:o[k]}));
  out.marker_attributes=top(counts.attrs);out.custom_elements=top(counts.custom);out.class_tokens=top(counts.classes);
  out.note='Evidence for LLM probe selection only; not a framework gate, semantic classifier, or completeness proof.';return out;
}
"""

SEED_TABLE_FROZEN = r"""
() => {
    // 表格冻结列 + 横向滚动通用探针（技术路径无关：几何区域 + sticky 语义 + 平台滚动信号）
    var parts = [].slice.call(document.querySelectorAll('table')).filter(function (t) {
        return t.querySelector('th') && t.getBoundingClientRect().width > 0;
    });
    var result = { tables: [], stickyCells: [] };
    [].slice.call(document.querySelectorAll('th,td')).forEach(function (c) {
        var st = getComputedStyle(c);
        if (st.position === 'sticky') {
            result.stickyCells.push({ path: c.tagName.toLowerCase() + (c.className ? '.' + String(c.className).split(' ')[0] : ''),
                                      left: st.left, right: st.right, top: st.top,
                                      text: (c.innerText || '').trim().slice(0, 20) });
        }
    });
    parts.forEach(function (t) {
        var root = t.parentElement, up = t;
        while (up && up !== document.body) {
            var cnt = parts.filter(function (p) { return up.contains(p); }).length;
            if (cnt >= 2) { root = up; }
            up = up.parentElement;
        }
        var regions = [];
        [].slice.call(root.querySelectorAll('table')).forEach(function (p) {
            var r = p.getBoundingClientRect();
            if (r.width === 0) return;
            var rg = null;
            for (var i = 0; i < regions.length; i++) { if (Math.abs(regions[i].left - r.left) < 8) { rg = regions[i]; break; } }
            if (!rg) { rg = { left: r.left, tables: [] }; regions.push(rg); }
            rg.tables.push(p);
        });
        regions.sort(function (a, b) { return a.left - b.left; });
        var cols = [], frozenMap = {};
        regions.forEach(function (rg, ix) {
            var fz = null;
            if (regions.length > 1) {
                if (ix === 0 && regions[1] && rg.tables[0].getBoundingClientRect().right <= regions[1].tables[0].getBoundingClientRect().left + 8) fz = 'left';
                if (ix === regions.length - 1 && regions[ix - 1] && rg.tables[0].getBoundingClientRect().left >= regions[ix - 1].tables[0].getBoundingClientRect().right - 8) fz = 'right';
            }
            rg.tables.forEach(function (p) {
                [].slice.call(p.querySelectorAll('th')).forEach(function (th) {
                    var title = (th.innerText || '').trim().replace(/\s+/g, '');
                    if (!title) return;
                    var st = getComputedStyle(th);
                    var fz2 = fz;
                    if (!fz2 && st.position === 'sticky') { fz2 = (st.left && st.left !== 'auto') ? 'left' : ((st.right && st.right !== 'auto') ? 'right' : null); }
                    if (fz2) frozenMap[title] = fz2;
                    cols.push({ title: title, width: th.style.width || getComputedStyle(th).width, frozen: fz2 || null });
                });
            });
        });
        var scrollX = { enabled: false };
        [].slice.call(root.querySelectorAll('*')).slice(0, 400).some(function (c) {
            if (c.scrollWidth > c.clientWidth + 1 && c.clientWidth > 0) {
                scrollX = { enabled: true, scrollWidth: c.scrollWidth, clientWidth: c.clientWidth };
                return true;
            }
            return false;
        });
        if (cols.length) result.tables.push({ root: root.tagName.toLowerCase() + (root.className ? '.' + String(root.className).split(' ')[0] : ''),
                                              columns: cols, frozenColumns: frozenMap, scrollX: scrollX,
                                              regionCount: regions.length });
    });
    return result;
}
"""

SEED_SELECT_OPTIONS = r"""
() => {
    // 通用下拉/菜单面板选项枚举（技术路径无关：可见定位容器中的最大重复兄弟组）
    var best = { items: [], sig: '' };
    [].slice.call(document.querySelectorAll('body *')).forEach(function (el) {
        if (el.offsetParent === null) return;
        var st = getComputedStyle(el);
        if (st.position !== 'fixed' && st.position !== 'absolute') return;
        var kids = el.children;
        for (var d = 0; d < kids.length; d++) {
            var grp = {};
            [].slice.call(kids[d].children).forEach(function (c) {
                var sig = c.tagName.toLowerCase() + '|' + String(c.className).split(' ')[0];
                (grp[sig] = grp[sig] || []).push(c);
            });
            Object.keys(grp).forEach(function (k) {
                if (grp[k].length > best.items.length) { best.items = grp[k]; best.sig = k; }
            });
        }
    });
    if (!best.items.length) return { empty: true, note: '未发现展开中的选项面板' };
    return {
        sig: best.sig, optionCount: best.items.length,
        options: best.items.slice(0, 15).map(function (x) {
            var inp = x.querySelector('input');
            return { text: (x.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 40),
                     disabled: x.hasAttribute('disabled') || x.getAttribute('aria-disabled') === 'true' || /disabled/i.test(String(x.className)),
                     checked: x.getAttribute('aria-selected') === 'true' || /selected|checked|active/i.test(String(x.className)) || !!(inp && inp.checked) };
        }),
        note: '选项为原型预设样本，仅供样式判断，开发以接口数据为准'
    };
}
"""

SEED_CONTAINER_SCROLL = r"""
() => {
    // 全页可滚动容器清单（W3C 平台原语：scrollWidth/clientWidth/overflow）
    var res = [];
    [].slice.call(document.querySelectorAll('body *')).slice(0, 3000).forEach(function (e) {
        if (e.offsetParent === null) return;
        var st = getComputedStyle(e);
        var sx = e.scrollWidth > e.clientWidth + 1, sy = e.scrollHeight > e.clientHeight + 1;
        var rolling = st.overflowX === 'auto' || st.overflowX === 'scroll' || st.overflowY === 'auto' || st.overflowY === 'scroll';
        if (!sx && !sy && !rolling) return;
        res.push({ tag: e.tagName.toLowerCase() + (e.className ? '.' + String(e.className).split(' ')[0] : ''),
                   overflowX: st.overflowX, overflowY: st.overflowY,
                   scrollableX: sx, scrollableY: sy,
                   scrollWidth: e.scrollWidth, clientWidth: e.clientWidth,
                   scrollHeight: e.scrollHeight, clientHeight: e.clientHeight,
                   pageLevel: e === document.body || e === document.documentElement });
    });
    return { count: res.length, containers: res };
}
"""

SEED_COMPOUND_ROLES = r"""
() => {
    // 复合控件角色清单（技术路径无关）
    // 通用原理：任意“有多个可交互子角色且行为联动”的容器（分页器/Tab/步骤条/筛选组/树/穿梭框等）
    //   → 找到容器（含 ≥3 个可交互子元素的紧凑块）
    //   → 逐个子角色抽 {present, disabled, text/value, active/checked, aria-*} 
    // 不假设组件库；角色语义由 LLM 按上下文判断（不在此处硬编码）
    var DIS = /(?:^|[\s-])(?:is-?--?)?disabled(?:[\s-]|$)/i;
    function isVis(el) { if (!el) return false; try { var s = getComputedStyle(el); return s.display !== 'none' && s.visibility !== 'hidden'; } catch(x) { return false; } }
    function isDisabled(el) { return el.disabled || DIS.test(String(el.className)) || el.getAttribute('aria-disabled') === 'true'; }
    function isActive(el) { return /active|selected|checked|current/i.test(String(el.className)) || el.getAttribute('aria-selected') === 'true' || el.getAttribute('aria-current') != null; }
    function brief(el) { return (el.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 40); }

    // 候选容器：含 >=3 个可交互子元素（button/a/input/select/[role]）且总文本 < 200 字
    var INTERACTIVE = 'button, a, input, select, textarea, [role=button], [role=tab], [role=option]';
    var containers = [];
    [].slice.call(document.querySelectorAll('body *')).slice(0, 3000).forEach(function (el) {
        if (!isVis(el)) return;
        var kids = el.querySelectorAll(INTERACTIVE);
        if (kids.length < 3 || kids.length > 30) return;
        // 排除嵌套容器（只取最内层）
        var parent = el.parentElement;
        while (parent && parent !== document.body) {
            if (parent.querySelectorAll(INTERACTIVE).length === kids.length) return;
            parent = parent.parentElement;
        }
        var txt = (el.innerText || '').trim();
        if (!txt || txt.length > 200) return;
        var r = el.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) return;
        containers.push(el);
    });

    // 对每个容器抽角色清单
    var result = [];
    containers.slice(0, 20).forEach(function (c) {
        var roles = [];
        [].slice.call(c.querySelectorAll('button, a, input, select, textarea, [role=button], [role=tab], [role=option]')).forEach(function (el) {
            if (!isVis(el)) return;
            var tag = el.tagName.toLowerCase();
            var role = { tag: tag,
                         text: brief(el),
                         disabled: isDisabled(el),
                         active: isActive(el) };
            if (tag === 'input' || tag === 'textarea' || tag === 'select') {
                role.value = String(el.value || '').slice(0, 40);
                if (el.placeholder) role.placeholder = el.placeholder;
            }
            if (el.getAttribute('aria-label')) role.ariaLabel = el.getAttribute('aria-label');
            if (el.getAttribute('title')) role.title = el.getAttribute('title');
            roles.push(role);
        });
        if (roles.length < 3) return;
        result.push({
            containerCls: String(c.className).split(' ').slice(0, 3).join(' '),
            containerTag: c.tagName.toLowerCase(),
            childCount: roles.length,
            roles: roles.slice(0, 30)
        });
    });
    return { count: result.length, containers: result,
             note: '角色语义由 LLM 按上下文判断；禁用/激活态由类名与 aria 属性通用信号推断' };
}
"""

SEEDS = [
    {"name": "framework-hints", "match": "任意页面（技术实现线索初筛）",
     "desc": "只读收集 runtime 标记、资源名、custom elements、属性和类名分布；仅供 LLM 选择后续探针，不作框架门槛、语义分类或完整性证明",
     "code": SEED_FRAMEWORK_HINTS},
    {"name": "table-frozen-scroll", "match": "列表/表格容器（多列横滚+冻结列）",
     "desc": "探测表格冻结列（几何区域+sticky 双信号）与横向滚动状态；适用于任意组件库的表格实现",
     "code": SEED_TABLE_FROZEN},
    {"name": "select-options-generic", "match": "下拉/菜单面板（展开中）",
     "desc": "枚举展开中的选项面板（最大重复兄弟组，技术路径无关）；选项为原型预设样本，仅供样式判断",
     "code": SEED_SELECT_OPTIONS},
    {"name": "container-scroll-scan", "match": "任意页面（容器细节表现盘点）",
     "desc": "全页可滚动容器清单（横向/纵向/双向，含页面级滚动），用于布局框架的滚动形态盘点",
     "code": SEED_CONTAINER_SCROLL},
    {"name": "compound-control-roles", "match": "任意复合控件（分页器/Tab/步骤条/筛选组/树/穿梭框等≥3 子角色的紧凑容器）",
     "desc": "通用复合控件角色扫描（不锁组件库）：找到含 ≥3 个可交互子元素的紧凑容器，逐子元素抽 {tag, text, value, disabled, active, aria-*}；角色语义由 LLM 按上下文判断。适用于分页器/标签页/步骤条/筛选组/树/穿梭框/标签输入等所有复合控件",
     "code": SEED_COMPOUND_ROLES},
]

# ---------------- 索引与原语 ----------------

def probes_dir():
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "probes")
    os.makedirs(d, exist_ok=True)
    return d


def index_file():
    return os.path.join(probes_dir(), "index.json")


def _load_index():
    if os.path.exists(index_file()):
        try:
            with open(index_file(), encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"version": 1, "probes": []}


def _save_index(idx):
    with open(index_file(), "w", encoding="utf-8") as f:
        json.dump(idx, f, ensure_ascii=False, indent=1)


def _slug(name):
    import re
    s = re.sub(r'[\\/:*?"<>|\s]+', "_", str(name or "probe")).strip("_")
    return s[:60] or "probe"


def save_probe(name, match, desc, code, source="field"):
    """保存/更新探针（同名覆盖并保留创建时间）"""
    idx = _load_index()
    code = (code or "").strip()
    if not code:
        raise ValueError("Probe code is empty")
    if not code.lstrip().startswith("(") and not code.lstrip().startswith("()"):
        code = "() => {\n" + code + "\n}"
    entry = None
    for p in idx["probes"]:
        if p["name"] == name:
            entry = p
            break
    created = time.time()
    if entry:
        created = entry.get("created_at", created)
        idx["probes"].remove(entry)
    fname = _slug(name) + ".js"
    with open(os.path.join(probes_dir(), fname), "w", encoding="utf-8", newline="\n") as f:
        f.write(code)
    idx["probes"].append({"name": name, "file": fname, "match": match or "通用",
                          "desc": desc or "", "source": source, "created_at": created, "updated_at": time.time()})
    _save_index(idx)
    return fname


def list_probes(match=None):
    idx = _load_index()
    rows = idx["probes"]
    if match:
        kw = match.lower()
        rows = [p for p in rows if kw in (p.get("match", "") + p.get("name", "") + p.get("desc", "")).lower()]
    return rows


def find_probe(name):
    idx = _load_index()
    for p in idx["probes"]:
        if p["name"] == name:
            return p
    raise ValueError(f"Probe [{name}] does not exist. Available: {[p['name'] for p in idx['probes']]}")


def load_probe_code(name):
    entry = find_probe(name)
    f = os.path.join(probes_dir(), entry["file"])
    with open(f, encoding="utf-8") as fp:
        return fp.read()


def show_probe(name):
    entry = find_probe(name)
    return {"meta": entry, "code": load_probe_code(name)}


def run_probe(page, name):
    """在受信页面执行探针（只读诊断，不入事件流）"""
    code = load_probe_code(name)
    try:
        return page.evaluate(code)
    except Exception:
        return page.evaluate(f"() => {{ {code} }}")


# ---------------- CLI 命令实现 ----------------

def cmd_list(args):
    rows = list_probes(getattr(args, "match", None))
    if not rows:
        print("The probe library is empty. Use probe-save to add a probe.")
        return
    print(f"--- Probe library ({len(rows)} probes) ---")
    for p in rows:
        print(f"  [{p['name']}] Match: {p.get('match', '')} | Source: {p.get('source', '')}")
        if p.get("desc"):
            print(f"      {p['desc'][:90]}")
    print("Use probe-show --name X to inspect the code or probe-run --name X to run it on the current trusted page.")


def cmd_show(args):
    sh = show_probe(args.name)
    m = sh["meta"]
    print(f"[{m['name']}] Match: {m.get('match', '')} | Source: {m.get('source', '')}")
    if m.get("desc"):
        print(f"Description: {m['desc']}")
    print("--- Probe code ---")
    print(sh["code"])


def cmd_save(args):
    name = getattr(args, "name", "")
    if not name:
        print("ERROR: probe-save requires --name")
        sys.exit(1)
    code = ""
    if getattr(args, "file", ""):
        with open(args.file, encoding="utf-8") as f:
            code = f.read()
    elif args.text:
        code = args.text
    if not code:
        print("ERROR: probe-save requires --file <code-file> or --text <code>")
        sys.exit(1)
    fname = save_probe(name, getattr(args, "match", ""), getattr(args, "desc", ""), code, source="field")
    print(f"SUCCESS: Saved probe [{name}] to probes/{fname}")
    print("The probe library is for prototype mode only. Do not write to the test-mode Wiki directory.")


def cmd_run(args):
    if not getattr(args, "session", ""):
        print("ERROR: probe-run requires --session and runs only on a trusted page")
        sys.exit(1)
    from .state import connect, disconnect
    p, browser, page, _, _, cdp_stop = connect(args.session, getattr(args, "tab", None))
    try:
        res = run_probe(page, args.name)
        print(json.dumps(res, ensure_ascii=False, indent=2)[:6000])
    finally:
        disconnect(p, browser, cdp_stop)
