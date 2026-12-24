# -*- coding: utf-8 -*-
"""proto — 原型模式驱动实现包（由 scripts/proto.py 薄 CLI 调用）

模块划分：
  consts.py      共享常量（产物定位声明 STATEMENT）
  state.py       会话状态（pages/excludes/events/notes）与浏览器连接辅助
  js_scan.py     七层快照提取 JS（SCAN_JS）
  js_tap.py      注入/观察 JS（Toast 观察者/排除注入/浮层抓取/区域签名/元素查找）
  scan.py        init/pages/scan/scroll/exclude/note/status 命令
  tap.py         tap 命令（触发+观察+可逆还原+状态卡片）
  render_html.py 语义 HTML 还原渲染器（布局树/表格/分页/CSS token）
  render_md.py   MD 结构册渲染器
  emit.py        emit 命令（proto/ 产物编排）
"""

__version__ = "1.0.0"
