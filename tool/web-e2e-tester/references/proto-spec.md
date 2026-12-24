# 原型模式规范（Prototype Mode Spec）

> 本文件是 `web-e2e-tester` 技能**原型模式**的完整规范。主 SKILL.md 只保留流程引导与铁律，schema 与产物细节在此查阅。
> 实现载体：`scripts/proto.py`（经 `driver.py proto --proto-cmd <子命令>` 分发，也可直接调用）。

---

## 一、模式定义与产物定位

**原型模式**：针对在线/本地 HTML 类型原型（任意前端实现），做**可观察元素扫描 + 有证据的交互分支探索**，产出 `proto/` 结构化产物，供开发 LLM **不读图、不试错**地理解页面布局与逻辑。完整度限定在声明的可观察边界和扫描预算内；不得声称任意页面均已绝对穷尽。

> **产物定位 = 样式参考，非实现蓝图（铁律，必须写入产物）**
> 原型与目标项目可能使用不同组件库，相同视觉有不同实现路径。开发 LLM 应从产物中提取
> **视觉规格（token 级）与交互逻辑（状态机）**，再按**目标项目自身的组件库与编码规范**选择实现方式，
> 而非照搬原型的组件类名（`.el-*` / `.vxe-*` 仅为溯源参考）。

### 与测试模式的差异

| 维度 | 测试模式 | 原型模式 |
| --- | --- | --- |
| 目标 | 验证业务预期，pass/fail | 在声明观察范围内探索并产出结构化数据 |
| 截图 | 每步自动截图 | **默认不截**；仅非 DOM 渲染元素允许 crop（见第七节） |
| Wiki 沉淀 | postmortem + commit | **完全跳过** |
| 报告 | report.html | **不生成** |
| steps.jsonl | 报告数据源 | 不使用（产物不依赖） |
| 产物 | report/ | **proto/** |

---

## 二、命令参考

> 覆盖裁决：`resolve` 必须同时提供 `--proof-json`（结构化 event/state/scope 证据）与可选 `--reason`；仅有文字原因不会修改 coverage。跳转目标先 pending，经显式 `scope` 批准后才能 scan/traverse。

```bash
# 初始化（复用测试模式基建：动态 session / 浏览器 / 白名单 / 起始页）
python scripts/driver.py proto --proto-cmd init --session "{SESSION}" \
  --browser-path "{RESOLVED_BROWSER_PATH}" --prefixes "{TRUSTED_URL}" [--start-url "{TRUSTED_START_URL}"]

# 页面清单与范围登记：页面由 LLM 根据用户语义范围判定后显式纳入；原型起点可仅作菜单证据观察
python scripts/driver.py proto --proto-cmd pages --session "{SESSION}" --add-current "<页面显示名>" --scope-status included --scope-reason "用户语义范围与菜单上下文证据"
python scripts/driver.py proto --proto-cmd pages --session "{SESSION}" --list
python scripts/driver.py proto --proto-cmd scope --session "{SESSION}" --page "<候选页>" --scope-status excluded --scope-reason "不属于本轮语义范围"
python scripts/driver.py proto --proto-cmd scope --session "{SESSION}" --page "<候选页>" --scope-status included --scope-reason "用户语义与菜单上下文相符"
python scripts/driver.py proto --proto-cmd scope --session "{SESSION}" --page "<候选页>" --scope-status pending --scope-reason "菜单/父级语义不足，待进一步判定"


# 全量快照（七层 schema，含交互元素编号 stamping）
python scripts/driver.py proto --proto-cmd scan --session "{SESSION}" --page "<页面名>"

# 结构初筛：默认只 scan 已登记页并输出 frontier，不自动 tap
python scripts/driver.py proto --proto-cmd traverse --session "{SESSION}" --budget-seconds 300 --max-rounds 1
# LLM 主动探索候选：只读账本，不执行动作
python scripts/driver.py proto --proto-cmd frontier --session "{SESSION}"
# 关键流程账本：由 LLM 根据本地原型/需求/演示/验收材料登记，不硬编码业务名
python scripts/driver.py proto --proto-cmd flow --session "{SESSION}" --flow-action register --flow-id acceptance --title "整改验收" --source "本地演示脚本/验收材料"
python scripts/driver.py proto --proto-cmd flow --session "{SESSION}" --flow-action add-step --flow-id acceptance --step-id inspect-dialog --description "打开验收弹窗，核对可见字段与安全分支" --page "整改验收" --ref N --expected "弹窗结构与选项可见" --branch-key dialog-open --step-source "本地验收脚本 A7"
python scripts/driver.py proto --proto-cmd flow --session "{SESSION}" --flow-action add-step --flow-id acceptance --step-id accepted-result --description "验收后的状态与通知变化" --page "整改验收" --expected "按本地演示分支判据核对" --branch-key accepted --step-source "本地验收脚本 A8"
python scripts/driver.py proto --proto-cmd flow --session "{SESSION}" --flow-action update --flow-id acceptance --step-id inspect-dialog --flow-status verified --observed "实际观察到的弹窗字段与选项" --evidence "event:<真实事件ID>,state:<真实状态ID>"
python scripts/driver.py proto --proto-cmd flow --session "{SESSION}" --flow-action update --flow-id acceptance --step-id accepted-result --flow-status unresolved --reason "提交分支尚未执行；结果未观察"
python scripts/driver.py proto --proto-cmd flow --session "{SESSION}" --flow-action update --flow-id acceptance --step-id submit-result --flow-status unresolved --reason "提交分支尚未执行或结果未观察"
python scripts/driver.py proto --proto-cmd flow --flow-action list --session "{SESSION}"
# 分支收尾：LLM 完成当前面板/浮层 refs 后显式关闭；确认分支须先完成确认前取证与结果态 scan
python scripts/driver.py proto --proto-cmd branch-close --session "{SESSION}" [--ref N]
# 可选旧式机械动作：仅显式开启，不能作为穷尽结论
python scripts/driver.py proto --proto-cmd traverse --session "{SESSION}" --auto-tap [--auto-branch]

# 触发单项交互 + 自动观察
python scripts/driver.py proto --proto-cmd tap --session "{SESSION}" --ref 12 [--action fill --text X]
python scripts/driver.py proto --proto-cmd tap --session "{SESSION}" --ref 15 --confirm   # 先记录确认框，再点正向按钮并观察结果态
python scripts/driver.py proto --proto-cmd tap --session "{SESSION}" --ref 8 --no-revert  # 保留弹窗现场

# 按 scan 发现的稳定容器 ref 滚动（懒加载/虚拟列表触发后需重新 scan；selector 自动从 task ref 定位）
python scripts/driver.py proto --proto-cmd scroll --session "{SESSION}" --task-id task_scroll [--selector css-override]

# 排除规则（对话驱动：起始口径 + 中途追加）
python scripts/driver.py proto --proto-cmd exclude --session "{SESSION}" --rule "css:.demo-mark" --source "起始口径"
python scripts/driver.py proto --proto-cmd exclude --session "{SESSION}" --rule "text:查看历史版本" --source "中途追加"

# 批注收录（AI 把页面批注抽屉全文存入）
python scripts/driver.py proto --proto-cmd note --session "{SESSION}" --page "<页面名>" --title "页面批注" --text "..."

# 生成产物（emit 前完成 scan/tap/note）
python scripts/driver.py proto --proto-cmd emit --session "{SESSION}" --out "{目录}" [--project 代号] [--pages "<页名1>" "<页名2>"] [--force-incomplete --incomplete-reason "明确接受的缺口"]    # 默认 coverage 门禁；force 必须记录接受原因
# 探针片段库（现场探查沉淀，与测试模式 wiki 零冲突；详见第十节）
python scripts/driver.py proto --proto-cmd probe-list [--match 形态]
python scripts/driver.py proto --proto-cmd probe-show --name X
python scripts/driver.py proto --proto-cmd probe-save --name X --match 形态 --desc 描述 --file 代码.js
python scripts/driver.py proto --proto-cmd probe-run --name X --session "{SESSION}"

# 进度查看 / 关闭清理（close/cleanup 沿用测试模式命令，cleanup 会一并清理原型会话文件）
python scripts/driver.py proto --proto-cmd status --session "{SESSION}"
python scripts/driver.py proto --proto-cmd coverage --session "{SESSION}"
python scripts/driver.py proto --proto-cmd resolve --session "{SESSION}" --task-id task_xxx --resolve-status unreachable --reason "目标页已显式排除" --proof-json '{"kind":"scope_exclusion","target_page":"明确排除页","href":"#/exact-route"}'  # href 必须与该 ref scan 时记录的 href 完全匹配
python scripts/driver.py close --session "{SESSION}" && python scripts/driver.py cleanup --session "{SESSION}"
```

---

## 三、七层快照 schema（scan 产物，防漏核心）

每个页面状态版本一份 `snapshot`，保存于 `%TEMP%\agent_web_e2e_sessions\proto_{session}\{page}__{state_id}.snapshot.json`；页面记录保留 `snapshot_file` 指向当前版本及 `snapshot_versions[]` 历史。
样式提取使用 **computedStyle 白名单（39 项）**：display/position/flex-direction/justify-content/align-items/flex-wrap/gap/row-gap/column-gap/flex-basis/flex-grow/flex-shrink/align-content/grid-template-columns/order/padding/margin/width/height/min-width/max-width/background-color/background-image/color/font-size/font-weight/font-family/line-height/letter-spacing/text-align/text-decoration/border/border-radius/box-shadow/overflow/white-space/vertical-align/z-index/opacity。

| 层 | 字段 | 内容与去噪规则 |
| --- | --- | --- |
| ① meta/layout | `meta{url,title,ts,breakpoints}`、`layout`、`pseudos[]` | 可见元素树：tag/class/样式子集/直属文本/盒子尺寸/**伪元素内容（::before/::after 非空项）**；**布局语义完整保留**（flex-direction/justify-content/align-items/flex-wrap/gap/flex-basis/grow/shrink/align-content/grid-template-columns/order/width/margin/text-align）——对齐、换行、列宽分配均可从快照推导；跳过 script/style/template/br；**浮层根（el-overlay/el-drawer__wrapper/el-message-box/teleport 容器）从主树剥离**归入 overlays；单链折叠；节点预算 2600、深度 30；`meta.breakpoints`=样式表 @media 断点枚举（跨域样式表计数） |
| ② texts | `texts[]` | 全部可见文本节点（不限交互元素）+ 容器路径 + 字号/字重/颜色 |
| ③ forms | `forms[]` | 原生/ARIA/表单关联控件：label 证据、类型/placeholder/脱敏值/必填/disabled/options；类名仅补充提示 |
| ④ tables | `tables[]` | native table / ARIA grid 通用发现，已知组件适配器仅作增强；列形态、rowCount/摘要、横滚及 owner。computed-style sticky/fixed 和固定分片均为 `freeze_candidate`（`verified:false`），需滚动前后几何差分才能确认冻结。行值不持久化；浮层内当前可见表格一并采集 |
| ⑤ `paginations[]`（历史字段名） | 未验证控件簇 | 仅记录共享祖先/几何对齐的交互 refs；不依据文案、语言、数字形态或类名判断分页/筛选。语义需由动作前后状态差分验证，否则保持 `unknown-control-group` |
| ⑥ overlays | `overlays[]` | 当前可见 `<dialog>`/ARIA dialog/alertdialog 及可选库适配器；内部表格/表单随当前状态采集 |
| ⑦ icons/assets/nonDom | 三数组 | 图标类名清单（el-icon/vxe-icon/iconfont）；图片资源 URL（存档≠截图）；canvas/video 等非 DOM 渲染（crop 截图候选） |
| 附加 | `interactive[]` | 候选 refs：原生语义、ARIA、tabindex、contenteditable、内联事件与指针行为证据；新增 `explicit_role` 与 `aria{}`（name、expanded/selected/checked/disabled/live 等可观察状态），类名不能成为通用发现前提。ARIA 动态状态**不进入 ref identity**。新建 proto session 使用 identity v2（不含任何 `role`/`aria-*` 属性）；无版本字段的历史 session 继续按 legacy v1 复用旧 refs。
| 附加 | `tokens` | 颜色/字号/圆角/**间距（gap）**频次统计（emit 时聚合成 CSS 变量） |
| 附加 | `breadcrumb` / `excluded[]` | 面包屑；命中排除规则的元素摘要（只记 rule+文本 120 字，不展开子树） |

**stdout 回显**：scan 打印紧凑摘要（各层计数 + interactive 清单 + 布局树前两层轮廓），全量数据落盘不刷屏。

---

## 四、tap 状态变化卡片（分支探索的原子操作）

`tap --ref N` 单次调用完成：**解析元素 → 执行 → 稳定等待 → 观察状态签名/浮层/路由/接口名 → 判定后继分支 → 回显状态卡片**。tap 前保存表单/选择/ARIA tab/真实滚动容器快照。新浮层/面板/有意义状态变化默认保留现场并登记后继 scan/frontier；**tap 不自动关闭刚暴露的分支**，避免截断 LLM 的观察与选择。由 LLM 完成当前 branch refs 后显式调用 `branch-close`。DOM 恢复不表示服务器副作用已回滚。

- **Playwright 点击失败自动 JS 兜底**（teleport 浮层遮挡指针的场景）；
- **分支保留与显式关闭**：新浮层/面板作为分支现场保留；LLM 先读取 frontier、scan 并选择内部 refs，完成后用 `branch-close` 关闭面板（回点触发元素/必要时 Escape）和浮层（取消/关闭/×）。`--no-revert` 表示明确保留现场。自动关闭只存在于显式 `traverse --auto-tap` 兜底模式，默认 traverse 不点击。
- **条件分支闭环**：新状态 scan 后，frontier 列出该 state 内部 refs；LLM 需选择并逐项验证有信息增益的控件，不能把“已 scan/已生成模板”计为交互已覆盖。每次动作后重新观察并刷新 frontier；若分支因选择而关闭，LLM 判断是否有必要重开继续其它选项。原型确认框需先保存确认提示与按钮结构，再点击正向确认并 scan 结果态；确认前和确认后都作为分支证据，不能用取消替代结果分支。
- **branch state frontier**：`frontier` 只读列出 base/branch state、trigger、refs 和结构任务。LLM 主动决定探索哪个状态、打开哪个面板、选择哪些选项以及何时关闭；脚本不默认重开或穷举。可用 `tap`/`js`/probe 执行动作，`scan` 后刷新 frontier，完成后 `branch-close`。显式 `traverse --auto-tap --auto-branch` 仅为机械兜底，不能作为穷尽证明。
- **LLM 主动探索循环（强制）**：`traverse` 默认仅初筛并输出 frontier；LLM 每次读取 frontier，基于页面语义、可观察证据、信息增益与风险选择一个或一组相关动作，操作后 scan / 对比状态并刷新 frontier。不得按同一固定顺序机械点击 refs，不得只等待脚本输出。
- **接口名记录**：注入 api hook，卡片附该步触发的接口（method + URL 末 10 条），供开发对照 mock；
- **路由切换与自动归入**：URL 变化时目标页若已登记则提示重新 scan；未登记则**自动归入 pages 清单**（名取路径尾段，标 `needs_scan`）并加入 scan_state 队列。自动页 scan 完成后默认纳入 emit；未 scan 会被覆盖门禁阻断，不再静默排除；
- 每次.tap 事件追加进会话状态（`{session}.proto.json` 的 `events[]`），emit 时渲染为状态机。

卡片字段：`ref/target/action → {url_before/url_after, parent_state/state_id/discovered_refs, branch_exposed, action_class/outcome, state_snapshot/restore_result, toasts[], overlay/panel, confirmation_overlay/confirmation_result/confirmation_result_state_id, apis[], zones, target_disabled, action_taken, geometry_evidence}`。`geometry_evidence` 仅记录有限采样与简短 tag/role/class hint，不含完整遮挡文案；它是诊断附加项，不改变 action classification、event identity 或去重。`action_class` 按操作原语记录 `read_only/reversible_candidate/selection_candidate/navigation_candidate/submit_candidate/unknown-effect`，不是授权；不以按钮文案推断副作用。敏感输入必须写 `<redacted>` 且不得自动回填。
- **`target_disabled`**：tap 时该元素是否已禁用——用于区分「点了禁用按钮」与「点了可用按钮但无响应」；前者常见于「已到第一页点首页」「表单校验未过点提交」，后者常意味着「原型未实现」或「接品未对接」，是 LLM 补采的判断依据。
- **`action_taken`**：由观察差分归纳为 `navigation` / `overlay_open` / `panel_open` / `form_input` / `form_change` / `list_refresh` / `table_change` / `selection_change` / `scroll_change` / `structure_change` / `content_change` / `toast` / `none`；事件另记 `semantic_evidence` 与 `semantic_domains`。不得仅凭表格变化直接称为 filter/pagination；须有控件动作与状态差分关联证据。

组件/字符颜色标识：采集层记录 computedStyle（interactive.style/texts.style/tag·link·panel·overlay 色）与元素标签（buttons.el），框架相关色值由 LLM 经 js 原语 getComputedStyle 直接从页面元素标签获取；结构册导航显示：route_changed 行渲染目标页名（route_page 或 pages 匹配），浮层行仅字段计数+“布局明细见 state-machine.json”指针（栅格/DOM 细节全在 json，md 不做推断）。

---

## 五、proto/ 产物规范（emit）

`coverage.ready_to_emit` 的判定范围是**当前显式登记的页面、状态、refs、转移和探索任务**。这只是账本完成的必要条件，不是“LLM 已复核行为”的证明。每个 `completed/unreachable` 终态必须有状态/事件可核验的 `resolution_evidence`，coverage 会重验全部终态证据；自由文本 `--reason` 只作说明，不能单独解除待办。不同 page/state 的同 ref 不可抵账。新导航目标默认 `pending`，必须显式 scope 决策后才能 scan/traverse。弹窗/面板 scan 只证明该表面可见；内部 refs 仍逐项探索，下拉/级联/搜索面板须实际展开、scan 后验证选项及差分。emit 前仍需按第八节完成主动探索；当前工具只门禁账本和关键流程，不会机械证明 LLM 已逐项做 frontier 语义复核。README 是面向后续开发 LLM 的精简交接文档：首屏声明产物定位与完整性状态，随后保留必要前提、产物索引、推荐阅读/实施顺序、未确认范围及影响实现的限制。阅读指导需说明如何按 state/ref 对照 `state-machine.json` 与 snapshot，区分已观察事实、需求预期、mock 样例和未验证项，并先形成目标项目映射再编码。建议逐页打开完整 snapshot，沿 `layout` 树阅读节点、嵌套与顺序，特别检查结构册可能压缩的复合控件与行内内容；这是阅读指引，不是额外门禁或查阅记录要求。对尚未探索或证据不足的分支，若用户提供可读原型文件，可按任务需要查找相关实现线索以补充理解；须将静态文件推断与运行时实测分开标注，不据此扩大需求范围。完整 refs、计数和阻断原因保留在 `data/coverage.json`，不要在 README 重复展开 schema 或逐项统计。显式 `--force-incomplete` 必须提供 `--incomplete-reason`，README 保存接受原因和未决缺口；强制草稿不得显示为门禁通过。所有产物均包含 `data/coverage.json`。`--pages` 限定范围时，门禁同样限定到所选页及其关联任务。

```
proto/
  index.html                  # 页面清单导航 + 定位声明
  pages/<page>.html           # 语义还原：默认态 + <template data-branch="..."> 隐藏分支区块 + 注释
  data/<page>.md              # 结构册（主读层，llm 直接读）
  data/<page>.snapshot.json   # 机器层原始快照
  data/state-machine.json     # 分支状态机（events 渲染）
  data/coverage.json           # 覆盖度账本（已触达/未触达/不可达/待办）
  annotations/<page>.md       # 页面批注全文 + 排除说明（含来源）
  assets/                     # 资源存档（图片 URL 下载 / 非 DOM 渲染 crop）
  README.md                   # 开发交接：必要前提 + 产物索引 + 开发 LLM 阅读/使用顺序 + 未确认范围与限制
```

### 5.1 HTML 还原规范（语义化 + CSS 变量 token）

- 布局映射：`el-header→header`、`el-aside→aside`、`el-main→main`、表格→真实 `<table>`、表单→`<form>`、分页→`<nav>`；
- 样式：`:root` 聚合 token（颜色/字号/圆角按频次命名 `--c1..--cn`/`--fs1../--r1..`）；元素用**内联 style 引用 var(--..)**，只写非默认的白名单属性；
- 分支呈现：tap 捕获的浮层、面板、路由转移与语义状态差分均可渲染为 `<template data-branch="..." hidden>`；描述包含触发 ref、通用语义域与证据。浮层/面板保留结构摘要，状态分支记录 `action_taken`、`semantic_domains` 与 `semantic_evidence`；Toast 也是反馈分支。
- 机器契约：每页 html 内嵌 `<script type="application/json" id="__PROTO_DATA__">`（完整快照），单文件即可被程序提取；
- 精度要求：**结构正确 + token 准确**，不做像素级还原；产物为初步推理脚手架，README 必须声明。

### 5.2 MD 结构册格式

每页一册，**紧凑单行优先**（全量细节在 snapshot.json 机器层，结构册不重复转写），固定章节：`概览（路由/标题/采集视口/面包屑/断点，一行）→ 1 布局骨架（缩进树：容器+文本+伪元素+关键样式+**布局语义（flex 对齐/换行/间距/列宽分配）**一体）→ 2 组件清单（2.1 表单含面板要素｜2.2 表格列形态单行式：列名(宽)[冻结] cellType=… 枚举样式=… 动作=…，不填行值｜2.3 分页器）→ 3 交互语义与覆盖度（tap 实测表+未触达清单）→ 4 样式 token（Top，含间距）→ 5 图标与资源 → 6 排除说明与批注指引`。

### 5.3 README 必含

首屏定位声明（第一节引用语原文）、阅读指南（先读 md 册 → 查 json 溯源）、**七层快照结构说明（各层字段/内容/何时深查，引导开发 LLM 深度消费 snapshot.json）**、页面覆盖清单、**mock 数据声明（条数/状态/枚举/日期等均为原型预设，仅供形态与样式判断，真实数据以实际接口与需求裁定）**、已遍历交互统计、已知局限。

---

## 六、排除机制（对话驱动）

- **起始口径**：用户任务描述中的排除声明，Agent 解析为规则并 `exclude --source "起始口径"` 登记；
- **中途追加**：用户打断说明，`exclude --source "中途追加"` 登记；
- 规则格式：`css:<选择器>`（元素及其后代全部剪枝）或 `text:<文本>`（包含该文本的最小元素剪枝）；
- **补位语义（强制）**：排除 = 从布局流整体摘除，而非视觉隐藏——被排除元素不渲染、不保留自身高度/margin/padding 占位，其下方兄弟元素自动上移补位；若上游容器因子元素全部被排除而空壳（无剩余子节点且无直属文本），空壳**级联剪枝**并记入排除清单（规则标记 `[级联剪枝]`），结构性根容器（#app/app-container 等）与带 id 锚点除外；产物（还原 HTML/结构册）呈现“被排除元素从未存在过”的布局；
- scan/emit 全程生效；产物「排除说明」章节逐条记录规则与来源，被排除内容仅记摘要不展开（含级联剪枝命中的空壳容器）。

---

## 七、截图三分类禁令

| 类别 | 判定 | 处理 | 截图？ |
| --- | --- | --- | --- |
| CSS 可还原 | 颜色/形状/边框/阴影/圆角/布局可表达 | 一律文本描述 + 样式 token | **禁止** |
| 图片资源 | `img`/背景图有资源 URL | 记录 URL，emit 时下载存档至 `assets/` | 否（存档≠截图） |
| 非 DOM 渲染 | canvas 图表/地图等 | `crop` 局部截图 → `assets/`，结构册引用 | **唯一允许场景** |

---

## 八、LLM 主动探索协议（机械初筛之后的第二层判定）

机械 scan/tap 提供“此刻观察到什么”，不能单独回答“页面还有什么行为分支”。LLM 必须将快照、转移和 coverage 作为证据输入，主动探索、对比并给出限定范围的停止结论。

### 8.1 状态探索循环

1. **读取状态基线**：检查当前快照、进入该状态的动作、交互 refs、表单/表格/滚动/浮层、扫描预算与已知边界。将机械输出视为观测，不视为页面规范。
2. **建立探索假设**：按可观察线索提出下一步可能行为（展开/收起、内容切换、数据变化、导航、选择、无可观察响应等）。每项写出支持证据、反例/未证实点、待执行验证动作；不按少数案例、文案语言或类名建立封闭的语义分类表。
3. **选择动作**：按“信息增益高、风险低、可恢复优先”排序。hover/只读优先，其次是已判断为安全的可逆候选；副作用不明标 `unknown-effect` 并谨慎停在人工授权边界。原型探索按用户授权遍历提交类按钮并记录实际前后态；不得越过页面白名单或对服务器副作用作回滚假设。
4. **执行与对比**：记录前态→动作→后态。比较 URL、交互候选及其属性/可见性、DOM/ARIA 形状、表单状态、表格数据摘要、滚动位置、浮层及其它变化；同时主动寻找反证。只记录证据支持的语义；仅有文本/数字/样式差异时，保留 `unknown`，不直接命名分页/筛选等功能。
5. **展开条件分支**：任何有意义的差异都成为后继状态。保留现场、重新 scan；比较前后 refs 和结构差集，逐项登记新候选与其来源状态。条件元素未被机械识别，不构成其不存在的证明：LLM 应根据可见布局、可聚焦/指针/ARIA 线索和动作结果提出补充候选；证据不足时记录未决线索及影响。
6. **回到探索前沿**：更新假设为 supported / rejected / unresolved；在所有待办状态中重新选择下一项。每轮都查 coverage、pending 任务、预算截断和未知边界，避免仅沿一个分支深入而遗留其它分支。
7. **主动挑战机械盲区**：检查快照中未登记为 interactive 的可见元素/区域，结合焦点/指针/ARIA、相邻控件关系、动作后出现/消失内容和跨状态变化，提出有证据的额外候选。选择安全的区分性动作验证；没有证据时不盲点所有节点，而是记录采用过的线索、未验证区域和可能影响。

### 8.2 关键流程账本（避免结构扫描替代逻辑验证）

从原型内演示脚本、需求/验收资料或用户明确目标中，由 LLM 提取本轮关键流程，并以 `flow register` 建账；每个流程拆成可核验步骤，关联页面、触发 ref、预期观察点和来源。此账本不由脚本按业务按钮名称猜测或自动生成。

步骤状态为 `planned / in_progress / verified / unresolved / blocked / not_applicable`。每步可登记 `source`、`expected` 和 `branch_key`，更新时记录 `observed` 实际观察。`verified` 必须有非空 `observed`，且附可追溯的 `event:<id>` / `state:<id>` 引用；event/state 必须真实存在于当前会话账本，coverage 会再次核验，任意字符串与失效引用均不通过。`unresolved`、`blocked`、`not_applicable` 必须说明理由。预期只用于提出观察判据，不是实际结果。用户本轮未选择/未授权提交时，提交步骤应记 `blocked` 并说明结果未验证；用户已要求探索提交分支时，应点击并记录结果态，再根据观察证据更新流程状态。打开弹层、观察可逆局部交互仍应在声明范围内完成。

关键流程需将“入口状态”和“业务结果”拆成不同步骤与 `branch_key`。例如打开验收弹窗只可验证“验收弹窗出现、字段/选项可见”；它不验证验收提交后的销号、二次整改、转线下处置、清单纳入或通知分支。相同弹窗的重复打开属于重复观察，不增加结果分支覆盖。每个结果步骤必须各自对应实际观察与证据；本轮未执行时保留 blocked/unresolved，不得伪称已验证。

关键流程范围内存在非 `verified` / `not_applicable` 步骤，或 verified 缺实际观察/有效证据，都会阻断默认完整 emit。`frontier` 展示流程步骤与状态；动作后带 `discovery_source` 的状态尚未 scan 时单独列入 `post_action_scans_required`。`coverage.json` 和产物 `data/critical-flows.json` 保留流程来源、步骤、证据和缺口。强制草稿仍可 `--force-incomplete` 生成，但缺口必须显式保留。

### 8.3 跨状态对比记录

每条重要探索记录至少包含：`from_state`、触发动作/ref、`to_state`、实际变化及证据来源、支持/反驳了哪些假设、新 refs 是否已 scan/覆盖、待继续探索项、未知/授权边界。相同 ref 在不同状态是不同的覆盖责任；状态摘要一致不等于服务端业务状态一致。只在状态与观察结果都相同时合并重复探索记录。

### 8.4 停止与范围内完成声明

以下条件全部满足，才可报告“**在声明范围内探索完成**”：登记范围内每个发现状态已 scan；每个有证据的候选已验证或经具体动作/权限/技术限制核验后说明不可执行；状态变化的后继分支已展开；新出现 refs 已处理；未解释的可见线索与状态差分已复查；无 pending/running 任务、未处理预算截断或 coverage 缺口。LLM 探索过程中产生的候选、分支和未决事项应先更新到对应账本；随后 `ready_to_emit=true` 表示该声明范围的已登记账本满足机械完成条件。该结论不扩张至未纳入声明范围的对象。`unknown` 是探索状态而非快捷停止理由：只要仍有安全、获授权且能区分假设的验证动作，就继续；确无可行验证时记录已尝试的区分方式、剩余不确定性及影响，并将对应事项留在账本中作 unresolved/incomplete。不得将机械无发现或“所有初始 refs 已点击”当作范围扩展与记录工作的替代。

该停止声明是对本次页面范围、可观察证据和授权范围的结论，不等同于任何实现都能被绝对穷尽。


---

## 八.5、LLM 主动探索与 emit 前范围内验收（强制）

> 机械采集（scan/tap）是初步筛查，只能提供执行时刻的可观察事实；LLM 是第二层判定者，必须按第八节主动提出/验证假设、跨状态比较、展开条件分支并复查未解释线索。未经该过程不得将探索报告为完成或默认 emit。

| # | 确认项 | 复核方式 | 不通过时动作 |
| --- | --- | --- | --- |
| 1 | **假设与反证** | 每个状态是否列出主要可验证行为假设、支持/反对证据及 unresolved 项；是否仅重复机械输出而未主动推理 | 针对未解释线索设计安全验证；不能验证时明确记录边界与影响 |
| 2 | **状态转移对比** | 重要动作是否比较 from/to 状态、URL、ARIA/DOM、refs、表格/滚动/浮层；结论是否与证据强度匹配 | 重新 scan/执行授权动作，或将语义降为 unknown |
| 3 | **候选外线索** | 是否复查可见但未进入 interactive[] 的疑似可操作节点、视觉组、键盘/焦点线索与新增条件内容 | 提出显式候选并在安全范围内验证；不能仅因机械未登记而判定无交互 |
| 4 | **条件出现元素** | 每个有意义状态变化是否保留现场、后继 scan 登记新增 refs，并形成逐项覆盖责任 | 扩展后继状态并扫描；在新 refs 处理前不能将分支结案 |
| 5 | **分支前沿** | 是否对所有待探索状态/控件簇迭代，而非只探索一个主路径；coverage 是否存在 pending 或预算截断 | 按信息增益与风险排序继续探索；记录单项不可达原因 |
| 6 | **浮层/复合区域** | 可见浮层、面板、表格、表单与其中新 refs 是否在打开状态下 scan；是否比较开/闭或切换状态 | 保留现场重新 scan；库类名只作提示，不作语义证据 |
| 7 | **范围与边界** | 页面范围、白名单、敏感值、写操作授权、不可观察边界是否明确；停止声明是否仅限已声明范围 | 补授权/调整范围，或记录 unresolved/incomplete；不得宣称绝对穷尽 |
| 8 | **结构事实复核** | `shape.cellType/enumStyles/actions` 等机械摘要有无与其它状态/证据冲突 | 重新 scan 或补充有边界的证据，不以单次快照覆盖反证 |

**探索输出记录**：每轮更新状态前沿与假设清单（支持/否定/未决）、动作及前后态证据、新 refs、待办/边界、停止理由，并把这些探索结果登记到对应状态/任务。继续循环：按安全性和信息增益选择下一项 → 动作/观察 → 对比 → 后继 scan → 更新 coverage。第 8.3 节的范围内停止条件满足后，`coverage.ready_to_emit=true` 确认当前已登记账本收敛；随后 emit。若仍有未决事项，将其保留在账本并按 incomplete 处理，不得把它们隐含排除在声明范围之外。

---

## 九、会话文件与清理

| 文件 | 内容 |
| --- | --- |
| `{session}.proto.json` | schema_version/pages/excludes/events/notes/states/exploration_queue/critical_flows（页面状态、待办与关键流程账本） |
| `proto_{session}/` | 各页各状态版本 snapshot.json 与 coverage.json |

`cleanup --session X` 已支持清理上述两者（`dcore/lifecycle.py`）；报告式清理汇报口径一致。

### 9.1 页面语义范围与导航身份

- **语义范围账本**：用户给的是语义范围，不要求预先给出完整 URL/页面清单。LLM 先 scan 原型起点的菜单/链接证据（层级、文本、`href`、标题/面包屑），再将识别结果逐页以 `scope_status=included|excluded|pending` 登记；代码不得内置某项目/模块/菜单名称表。原型起点是否纳入由本轮语义范围决定。
- **遍历守卫**：新 href/路由落点只登记为 `pending`；tap/traverse 不得自动晋升 `jump_target`。LLM 必须依据本轮用户范围、来源交互和目标页标题/目录，通过 `scope --scope-status jump_target` 显式批准后，才可 scan/traverse。菜单、标签栏、面包屑等 chrome 导航不能仅因可点击就扩展范围。`jump_target` 仍产出快照并单独标记；`excluded` 优先级更高，不扫描、不遍历。
- `canonical_url` 在显式页面登记/纳入时确定；scan 另记 `observed_url`，观测到错页或重定向不得改写 canonical。导航落点必须与目标页面身份核验一致，否则拒绝在错误内容上 scan。

### 9.2 状态指纹、稳定 ref 与探索队列生命周期

- `ref=pN` 使用版本化 route + DOM 结构地址身份。新 proto session 的 identity v2 不包含 `role`、任何 `aria-*` 或动态状态；role/ARIA 只写入 observation。历史 state 缺少版本字段时继续使用 v1 键规则，避免升级后已有 refs 整体漂移。
- `state_id` 使用语义状态指纹：路由、面包屑、表单、分页、表格结构、浮层身份、定位行与摘要；忽略可见节点形状、滚动位置、吸附层、全文本哈希等视觉噪声。tap 阶段可用前后区域签名的稳定字段作为兜底，避免同一语义状态因动画或重排而分裂。
- 每状态保存 `scan_generation` 与当前 `interactive_refs`。同一 `state_id` 重扫时，对候选集合做对账：仍存在的 ref 沿用原任务/覆盖状态；新 ref 建新任务；消失的 pending/running tap ref 标记 `superseded`，记录代次和原因，不算已覆盖、也不再阻塞 `ready_to_emit`。候选扫描被截断时，不得因 ref 未出现在不完整快照中而 supersede。
- tap 任务幂等键只使用 `page + state_id + stable ref`，不含可变 label/text/value；历史重复任务按同状态同 ref 合并。`superseded` 保留在 `coverage.json` 的独立审计清单中，不混入 pending/unreachable/covered 计数。若该 ref 后续重现，可重新激活其任务。
- 状态/转移分别计数；不同状态的 ref 任务互不合并，仍需探索不同状态中的分支。滚动任务绑定状态与稳定容器 ref；一次滚动不能批量完成多个任务。
- 队列是显式探索待办；任务入队本身不执行操作。原型模式显式启用 `--auto-tap` 时，会点击包括 `submit_candidate` 在内的已分类控件并记录结果态。`resolve completed/unreachable` 必须附 `--proof-json` 并由代码核验；自由文本 `--reason` 仅作说明，不改变覆盖状态。可核验证据包括：成功 tap event、目标完整 scan、滚动差分后绑定的同页 scan、已扫描并实际关闭的分支事件、快照 disabled、失败 tap event、与同状态快照 href 精确匹配的显式 excluded 路由。coverage 对全部 completed/unreachable 任务重新验证证据。跨 page/state 同 ref 不得抵账。ref 被同状态完整重扫替代应使用内部 superseded 生命周期，不伪报 unreachable。tap 任务按状态隔离；scroll/control_group/frame 等结构任务在同一页面内按目标收敛。弹窗结构 scan 不会自动完成其内部 refs。
- 多页遍历按轮次均衡调度：每轮覆盖所有 included 页面，按分支覆盖少、未触达 refs 多排序；只有新 refs、浮层、面板或路由变化才登记后继 scan。
- `coverage` 输出状态、转移、当前有效 ref、superseded 历史、未知控件簇、滚动、浮层、frame、shadow root、候选截断等待办与边界；`coverage.json` 是可审计结果。发现截断或未完成后继 scan 时，默认 emit 必须阻断；`--force-incomplete` 仅生成带明确缺口说明的草稿。

### 9.3 状态恢复与敏感值

- tap 前快照可见表单、选择/复选/单选、ARIA tab 和实际可滚动容器；动作前后比较 overlay 基线，只把新出现或语义内容/控件/几何有变化的 overlay 当作本次结果。相同常驻 overlay 不重复计作新分支或触发关闭。
- tap 后若 panel 经“新增可见 + 非 grid region + 语义/交互结构证据”确认，或状态签名变化，保留后继状态供 scan；纯 fixed/absolute、空壳 dialog、表格固定列 wrapper 本身不构成新面板。无状态变化时才尽力恢复。
- 密码、token、验证码、手机号、邮箱、证件号等敏感字段在状态快照中必须写为 `<redacted>`，不得在自动恢复时回填。
- 自动恢复是 best-effort：自定义控件、业务提交、服务器端副作用无法通用回滚，必须通过事件结果显式说明；禁止将“页面看似恢复”当成业务数据已回滚。

**输出编码契约**：全链路（driver → proto/wiki/report 子进程）输出恒为 UTF-8——`enc_boot` 在各入口强制 reconfigure 三流并注入 `PYTHONUTF8=1`/`PYTHONIOENCODING=utf-8`（覆盖继承的 GBK 设置），Windows 控制台同步切 65001 码页；敌意环境（GBK 管道 + 旧式控制台 IO）字节级验证通过（scan/tap/emit/status 及错误路径全覆盖）。消费方若需机器读取，仍建议优先读快照 JSON 文件而非 stdout。

---

## 十、探针片段库（与测试模式 wiki 零冲突）

> 背景范式：scan 固化**可观察的 W3C/CSS/DOM 事实**，但这不等于浏览器标准能穷尽任意应用行为；组件监听器、非语义行为与服务端状态存在边界。未知形态由 LLM 在授权范围内探查；可复用的探查方式可沉淀为片段库。

| 维度 | 测试模式 wiki | 探针片段库 | 隔离措施 |
| --- | --- | --- | --- |
| 存储位置 | `wiki/tech_fingerprints/` + `wiki/projects/` | `scripts/proto/probes/`（原型模式专属） | 独立目录物理隔离 |
| 索引体系 | wiki.py 维护 index.json/index.md | 独立 probes.json（名称/适用形态/代码检索） | 不共用 wiki.py 写路径 |
| 卡片 schema | 标题/现象/解法 | 名称/适用形态/探针代码 | 格式互不兼容即互不污染 |
| 沉淀时机 | 试错后（postmortem 判定） | 探索中即用即存 | 各自独立流程 |
| 跨模式引用 | — | 技术栈指纹识别**只读**引用 tech_fingerprints | 只读不构成写冲突 |

**实施边界**：未知形态由 LLM 现场写一次性探针（结果进快照即可）；现场探针若可复用再沉淀入库。禁止将探针片段写入测试模式 wiki 目录。

**存储与命令**：
- 存储：`scripts/proto/probes/`（index.json 元数据 + `<name>.js` 探针代码）
- 命令：`probe-list [--match 形态]`（免会话）｜ `probe-show --name X`（免会话，打印代码）｜ `probe-save --name X --match 形态 --desc 描述 --file 代码文件｜--text 代码`（免会话）｜ `probe-run --name X --session S`（受信页面执行，只读诊断不入事件流）

**种子探针**（库初始化自动写入）：
- `framework-hints`——只读收集 runtime 标记、资源名、custom elements、属性/类名分布；仅作为 LLM 选择后续探针的证据，不是框架门槛、页面语义或完整性证明
- `table-frozen-scroll`——表格冻结列+横向滚动（几何区域+sticky 双信号，任意组件库）
- `select-options-generic`——展开中选项面板枚举（最大重复兄弟组）
- `container-scroll-scan`——全页可滚动容器盘点
- `compound-control-roles`——复合控件角色扫描（分页器/Tab/步骤条/筛选组/树/穿梭框等所有多角色控件，探针不锁组件库）

**使用流**：先运行 `framework-hints` 形成低置信技术假设 → LLM 选择与假设相关的通用观察探针 → 现场 `js` 探查/动作前后对比 → 可复用则 `probe-save` 沉淀 → 后续 `probe-run` 直接执行。框架提示只改变探针优先级，不改变候选发现门槛；所有语义和覆盖结论必须来自当前页面证据与状态转移。

---

## 十一、跨实现观察契约与验收标准

### 2.2 覆盖证据修复
- ref 任务的 `completed/unreachable` 只能由结构化 `--proof-json` 解决；`--reason` 只作说明。成功完成引用同页同状态 scan 所登记 ref 的 `event_id`；不可达只接受同状态 disabled 快照、真实失败 tap event，或同状态 scan 快照 href 精确匹配且已显式 excluded 的目标路由。coverage 会再次验证所有终态证据。
- 不允许跨 page/state 按相同 ref、相同文案或相同 href 抵账。每个 state 的候选责任独立。
- 默认范围候选跳转保持 `pending`；tap/traverse 不得自动设为 `jump_target`。用显式 scope 命令批准后才纳入扫描遍历。
- `--auto-tap` 执行 read-only/reversible/selection/navigation/`submit_candidate` 与明确识别的 `confirmation_candidate`；提交类按钮会真实点击并记录前后态，确认候选仅限确认容器内非取消按钮，自动遍历会先记录提示，再点正向按钮并 scan 结果态。普通 `unknown-effect` 仍跳过并留 pending。
- `--force-incomplete` 必须给 `--incomplete-reason`；README/coverage 保留接受理由与缺口，不显示门禁通过。


### 覆盖门禁修复说明（2.2）
- `unreachable` 与 `completed` 都必须有结构化 `--proof-json`；自由文本 `--reason` 不改变 coverage。支持的 proof 仅能引用当前会话中同页同 ref 成功/失败 tap 事件、同状态完整 scan、带后继 scan 与关闭记录的分支事件、快照 disabled 事实，或与 scan 快照 href 精确匹配且已显式 excluded 的目标路由。coverage 会重新验证所有终态 proof。
- `tap` 成功事件在落盘后才完成其确切源状态 ref；失败/超时不会隐式完成。
- 新路由仅登记 `pending`；只有显式 `scope` 决策并记录 `scope_decision_evidence` 后才可成为 `included/jump_target` 并扫描。不得从菜单、标签栏、面包屑自动扩大范围。
- overlay 静态摘要不代表内部交互已覆盖；内部可见 ref 仍需逐项处理，coverage 以普通 tap ref 账本阻断未触达控件。旧版已完成的 overlay/overlay_review 摘要任务迁移为 pending scan_state，要求重扫以登记内部 refs。未展开的 portal/popup 选项不会自动出现在快照，须主动展开再 scan。当前无独立 overlay-review 签认 CLI；README 必须说明实际展开/复核范围，不能将 overlay 摘要等同内部交互穷尽。
- coverage 会重新验证每个 completed/unreachable task 的 proof；缺失或失效的终态证据会阻断 emit。`--force-incomplete` 必须带 `--incomplete-reason`；README 和 coverage 必须保留接受理由及阻断项，不能显示成门禁通过。


### 11.1 发现与状态模型

- **元素**：候选以原生 HTML 语义、ARIA、tabindex、contenteditable、可见行为证据共同发现；事件监听器不可由标准 DOM 通用枚举，非语义节点候选带置信度。CSS 类名只能作提示/适配器，不可作通用扫描的必要条件。
- **状态**：由 URL 与可观察 DOM/ARIA/控件/表格/滚动/浮层签名描述；签名去敏感值并避免依赖扫描器注入的随机 ref。摘要相同不等于服务端业务状态相同。
- **转移**：记录 `from_state/action/to_state/observed_changes/restore_result`；只在状态和结果均相同的重复观测中去重。一个控件在多个状态可有多条独立覆盖待办。
- **条件出现内容**：动作后任一状态签名改变时保留页面现场并入队后继 scan。后继 scan 对新可见元素分配 ref；新增 refs 进入该状态待触达集合和队列，coverage 的 state/ref/transition 统计更新。未 scan、未触达或未显式不可达的条件元素都会阻断默认 emit。
- **定位跳转分支**：跨页跳转并定位到目标页某条数据（高亮/焦点行）是一类转移分支。定位证据以 `aria-selected`/`aria-current`/焦点所在行的可观察事实进入 `tables[].located_row` 与状态签名 `locatedRows`；不同定位目标构成不同后继状态，不按类名或文案枚举识别。
- **遍历范围守卫**：每轮探索必须先声明页面范围（由本轮任务显式给出，如“某组菜单页及其直连详情页”）；遍历中的任何跨页导航先对照范围——越界目标只记 `out_of_scope` 边界并返回来源页，不登记、不扫描、不遍历。原型起点（登录/入口落点）不一定在探索范围之内，是否探索由本轮声明范围决定，不写死任何具体页面。范围守卫使“链接把脚本带出范围”不再成为污染源。
- **控件簇语义**：共享父/祖先与几何对齐只构成待验证分组；不由语言文案、数字/图标形态、少数例子或库类名推断分页/筛选/步骤条。通过逐项操作与前后状态差分确认；证据不足写 `unknown`。
- **冻结/吸附**：computed `sticky/fixed`、固定分片或 viewport 几何仅为候选。只有对真实滚动容器操作前后有几何证据，才能标记行为已验证；无滚动范围或未验证时保持 unknown。

### 11.2 不可观察边界与停止条件

- open shadow root、同源 frame、closed shadow、跨域/未授权 frame、canvas/WebGL 与服务端状态须分别说明扫描和授权边界；不能将不可见当作空内容。
- `addEventListener` 注册不可由标准 DOM 可靠枚举；服务端副作用亦不能由 DOM 快照回滚或证实。限制进入 coverage/README 的边界说明。
- 完整 emit 的必要条件：登记范围内每个已发现状态已 scan；候选 ref 均已触达或带原因不可达；后继 scan 已登记；滚动、frame、shadow、未知控件簇队列无 pending/running；扫描预算无截断。仅代表已声明观察边界内完成，不宣称任意实现的绝对穷尽。
- 离线 fixture 只验证通用能力和边界行为，不定义目标页面类别或识别词表。
- `framework-hints` 和其它探针属于 LLM 辅助证据链：它们可以发现实现线索、建议后续检查方式，但不能替代 DOM/行为验证，也不能因为识别到某框架就套用该框架的组件语义。框架指纹是探索策略提示，不是交互候选门槛。

### 11.3 离线能力矩阵验收

独立 fixture 覆盖 native 控件/label、ARIA grid、无语义行为节点、sticky + 实际溢出容器、点击后条件出现的新控件、open shadow boundary、fixed div-grid、空/透明/视口外 dialog 壳。验收：不依赖框架类名；条件控件动作后有签名差分并可被后继 scan 发现；固定 div 网格不得被 panel 捕获；空壳或不可见 dialog 不记为 overlay；已有不变 overlay 不算本次动作新分支；冻结只标 candidate；不可扫描边界显式记录；fixture 不定义线上目标页面应出现哪些控件。

状态账本回归还须覆盖：相同结构节点销毁重建后 ref 稳定；同一状态重复 scan 不增长重复 tap 任务；同状态缺失候选以 `superseded` 留痕且不计 pending/covered；不同 state 的同一 ref 仍分别探索；候选发现截断时不得 supersede 未见 ref。

---

## 十二、复合控件描述规范（不锁组件库）

> 原则：任何 “多个可交互子角色且行为联动” 的容器（不限于分页器/Tab/步骤条/筛选组/树/穿梭框）都适用本节描述。避免将 "分页器/Tab/Tree" 等类型名作为探针逻辑中的判断点。

### 11.1 复合控件观察信号（用于生成待验证假设）

- 共享祖先、相邻几何或重复结构可用于提出 `unknown-control-group`，不是语义分类规则；布局/语言变化可能导致漏检或误分组，必须保留 confidence/unknown。
- 子元素可记录 DOM/ARIA 状态和 refs；具体角色名称只能由前后动作差分证据支持，不能按固定文案组合猜测。

### 11.2 复合控件产物结构（不锁例子）

```javascript
// 探针输出 schema（与探针返回值一致）
{
  count: <容器数>,
  containers: [{
    containerCls: '...主类前 3 个...',
    containerTag: 'div|nav|section|...',       // 任意 HTML 标签
    childCount: <角色数>,
    roles: [
      { tag, text, value?, disabled, active, ariaLabel?, title? },
      ...
    ]
  }],
  note: '角色语义由 LLM 按上下文判断；禁用/激活态由类名与 aria 属性通用信号推断'
}
```

### 11.3 LLM 对复合控件/候选簇的处理

1. 将 `roles[].text/value/active/disabled`、几何关系与 DOM/ARIA 结构作为线索；由它们提出多种可能解释，不把静态相似或文案形态当作行为结论。
2. 为各解释记录支持证据、反例与安全的区分性动作；逐项验证并比较前后状态/数据形状。确认前统一标记 `hypothesis/unverified`，语言未知或无文案时仍应根据结构和行为线索探索。
3. 若无安全验证动作、状态差分不足或证据冲突，保留 `unknown`，说明它对页面范围/后续实现的影响；必要时提交具体待授权事项，而非套用有限角色词表或静默忽略。
4. 将新发现的候选和后继状态加入状态化探索循环；只有已验证分支或明确处置的未决项，才能进入范围内停止判断。



## 十二、主动抽取类名变体包（探针维护使用）

```javascript
// 抽取探针在探查中遇到的所有 “看起来是变体但可能未被探针识别” 的类名
// 保存到 scripts/proto/probes/known-classname-variants.json
// 供后续 LLM 判断「该变体是否需要加到探针」使用
() => {
    // 上下文：探针遇到一个未知类名变体（如 is--disabled/disabled-btn）时
    // 调用本辅助 → 记录该类名、其变体（[前缀+]disabled[+后缀]）、出现位置、是否已用探针识别
    var m = location.pathname;  // 调用方传入上下文
    return { ctx: m, ts: Date.now() };
}
```

**设计点**：该辅助由探针在遇到遗漏变体时主动调用，不以硬挂技术库名（例如 is--disabled）为依据，而是记录“变体”本身。**不锁组件库名**。
