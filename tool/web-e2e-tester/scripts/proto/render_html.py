# -*- coding: utf-8 -*-
"""语义 HTML 还原渲染器：布局树 → 语义标签 + 内联样式(CSS 变量) + 表格/分页替换"""
from .consts import STATEMENT  # noqa: F401  （re-export 供 emit.py 统一引用）


BLOCK_DEFAULT = {"div", "header", "aside", "main", "footer", "nav", "section", "article", "form", "p",
                 "ul", "ol", "li", "table", "thead", "tbody", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}


def _style_str(s, varmap, drop_display_block=False):
    parts = []
    for k, v in (s or {}).items():
        if v in (None, "", "none", "0px", "auto", "normal", "rgba(0, 0, 0, 0)"):
            continue
        if drop_display_block and k == "display" and v == "block":
            continue
        vv = f"var({varmap[v]})" if v in varmap else v
        parts.append(f"{k}:{vv}")
    return ";".join(parts[:40])


def _esc(t):
    return (t or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _render_tree(node, ctx, depth=0):
    """把布局树渲染为语义 HTML（内联样式 + 语义标签映射 + 表格/分页替换）"""
    if node is None or depth > 24:
        return ""
    cls_ = node.get("c", "")
    tag = node.get("t", "div")
    sem = tag
    if tag == "div":
        if "el-header" in cls_ or "layout-header" in cls_:
            sem = "header"
        elif "el-aside" in cls_ or "sidebar" in cls_ or "el-menu" in cls_:
            sem = "aside"
        elif "el-main" in cls_ or "app-main" in cls_:
            sem = "main"
        elif "el-footer" in cls_:
            sem = "footer"
        elif "el-breadcrumb" in cls_:
            sem = "nav"
    style = _style_str(node.get("s"), ctx["varmap"], drop_display_block=(sem in BLOCK_DEFAULT))
    pseudo_note = ""
    if node.get("pb") or node.get("pa"):
        _pp = []
        if node.get("pb"):
            _pp.append("::before「%s」" % node["pb"])
        if node.get("pa"):
            _pp.append("::after「%s」" % node["pa"])
        pseudo_note = "<!-- 伪元素 %s -->" % _esc(" ".join(_pp))
    attrs = f' class="{_esc(cls_)}"' if cls_ else ""
    if style:
        attrs += f' style="{_esc(style)}"'
    # 表格替换
    if ("vxe-grid" in cls_ or "vxe-table" in cls_ or "el-table" in cls_) and ctx["tables"]:
        t = ctx["tables"].pop(0)
        return _render_table(t, ctx)
    if ("el-pagination" in cls_ or "vxe-pager" in cls_) and ctx["pagers"]:
        pg = ctx["pagers"].pop(0)
        return _render_pagination(pg)
    inner = _esc(node.get("x", "")) if node.get("x") else ""
    kids = "".join(_render_tree(c, ctx, depth + 1) for c in node.get("ch", []) or [])
    return f"<{sem}{attrs}>{pseudo_note}{inner}{kids}</{sem}>"


def _render_table(t, ctx):
    # 列形态渲染：表头下只放一条骨架行（“列名 → cellType(枚举样式/动作)”），
    # 不再填 mock 行值。开发看表时能直接拿到每列是什么控件 / 哪些枚举 / 哪些动作。
    heads = "".join(
        f"<th{_style_str_attr(c.get('width'))}>{_esc(c.get('title',''))}{(' [冻]' if c.get('frozen') else '')}</th>"
        for c in t.get("columns", []))
    sh_cells = []
    for c in t.get("columns", []):
        sh = c.get("shape") or {}
        ct = sh.get("cellType", "unknown")
        bits = [f"cellType=<b>{_esc(ct)}</b>"]
        if sh.get("enumStyles"):
            bits.append("枚举样式=" + "/".join(_esc(x) for x in sh["enumStyles"]))
        if sh.get("actions"):
            bits.append("动作=" + "/".join(_esc(x) for x in sh["actions"]))
        sh_cells.append(f"<td style='font-size:12px;color:#666'>{'<br>'.join(bits)}</td>")
    skeleton = "<tr>" + "".join(sh_cells) + "</tr>"
    return f"<table class=\"proto-table\"><thead><tr>{heads}</tr></thead><tbody>{skeleton}</tbody></table><!-- 列形态聚合，不填 mock 行值；共 {t.get('rowCount','?')} 行，rowDigest 仅入状态机 -->"


def _style_str_attr(w):
    return f' style="width:{w}"' if w else ""


def _render_pagination(pg):
    pages = "".join(
        f'<button class="proto-page{" is-active" if p.get("active") else ""}" {_style_str_attr(None)}>{_esc(p.get("n",""))}</button>'
        for p in pg.get("pages", [])
    )
    total = _esc(pg.get("total", ""))
    jd = ""
    if pg.get("jumper"):
        jd = f'前往 <input value="{_esc(pg["jumper"].get("value",""))}" placeholder="{_esc(pg["jumper"].get("placeholder",""))}" style="width:44px"> 页'
    sizes = f' 每页 {_esc(pg.get("pageSize",""))} 条' if pg.get("pageSize") else ""
    return f'<nav class="proto-pagination">{total}{sizes} {pages} {jd}<!-- 上一页禁用:{pg.get("prevDisabled")} 下一页禁用:{pg.get("nextDisabled")} --></nav>'


def _tokens_css(tokens):
    def top(mapname, prefix, n=10):
        items = sorted((tokens or {}).get(mapname, {}).items(), key=lambda kv: -kv[1])[:n]
        lines = []
        for i, (v, cnt) in enumerate(items, 1):
            name = f"--{prefix}-{i}"
            lines.append(f"  {name}: {v}; /* 使用 {cnt} 次 */")
        return lines, {v: name for name, (v, cnt) in zip([f"--{prefix}-{i}" for i in range(1, n + 1)], items)}
    cl, cmap = top("colors", "color")
    fl, _ = top("fontSizes", "fs")
    rl, _ = top("radii", "radius")
    css = ":root {\n" + "\n".join(cl + fl + rl) + "\n}"
    base = """
* { box-sizing: border-box; }
body { margin: 0; font-family: system-ui, -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; }
.proto-table { border-collapse: collapse; width: 100%; font-size: 14px; }
.proto-table th, .proto-table td { border-bottom: 1px solid #EBEEF5; padding: 8px 12px; text-align: left; white-space: nowrap; }
.proto-table th { font-weight: 700; background: #F5F7FA; }
.proto-pagination button { border: 1px solid #DCDFE6; background: #fff; min-width: 28px; height: 28px; margin: 0 2px; cursor: pointer; }
.proto-pagination button.is-active { color: #fff; background: var(--color-1, #348DFF); border-color: var(--color-1, #348DFF); }
.proto-branch { display: block; padding: 12px; border: 1px dashed #F56C6C; margin: 8px 0; background: #FDF6EC; font-size: 12px; color: #C45656; }
.proto-statement { padding: 10px 16px; background: #ECF5FF; border-left: 3px solid var(--color-1, #348DFF); font-size: 12px; color: #555; margin: 10px 0; }
"""
    return css + base, cmap
