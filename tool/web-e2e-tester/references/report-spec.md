# Web E2E 测试报告输出规范（Reference）

> 本文件是 `web-e2e-tester` 技能关于**测试报告输出**的权威规范。
> 它定义了：报告如何生成、目录结构、树形链路图形式、证据（Reference）引用方式、以及清理边界。
> 所有 Agent 在执行本技能并产出报告时，必须严格遵循本规范。

---

## 1. 核心目标

1. **Reference（证据）**：为测试流程中的每个关键步骤捕获可追溯的证据（截图、页面 URL、操作结果），供报告引用，做到"每一步都有据可查"。
2. **树形链路图**：把整个测试流程记录为**树形链路**，直观呈现主流程与分支流程（如嵌套弹窗、审批流、二次确认）的父子关系。
3. **双视图报告**：HTML 用于人工审查；`llm/test_audit.json` 和精简缺陷清单供开发 LLM。两边共用 `gid` 和 `seq`，根目录 `README.md` 说明核验与修复边界。

---

## 2. 报告生成流程（Agent 必须遵守）

### 2.1 每次测试结束前，必须询问用户

在 `close` / `cleanup` 之前，Agent **必须**主动询问用户：

> 是否生成测试报告？报告输出到哪个目录？

- 用户**同意生成** → 询问/确认**输出目录**（指定目录）。
- 用户**拒绝生成** → 跳过报告，直接进入清理流程。
- 用户**未指定目录** → 默认输出到当前工作目录（`./report`）。

### 2.2 生成命令

```bash
python scripts/report.py --session "{SESSION_ID}" --out "{指定目录}"
```

- `--session`：本次测试的会话 ID（与 init 时一致）。
- `--out`：报告根目录（指定目录）。缺省为当前工作目录。
- 报告生成后，向用户汇报报告文件路径。

### 2.3 报告不纳入清理范围

- 报告目录位于用户指定的**业务目录**下，**不属于** `%TEMP%\agent_web_e2e_sessions\` 临时目录。
- `driver.py cleanup` **只清理**临时目录下的 `profile_*` 与 `*.json` 会话残留，**绝不触碰**报告目录。
- 报告是交付物，应长期保留，Agent 不得擅自删除。

---

## 3. 报告目录结构（强制）

```
<指定目录>/report/
├── res/                 # 公共资源：所有截图证据（md 与 html 共同引用）
│   ├── shot_0001.png
│   ├── shot_0002.png
│   └── ...
├── attach/              # 测试附件源文件（html 报告引用）
│   ├── 需求文档.pdf
│   ├── 测试数据.xlsx
│   └── ...
└── html/
    └── report.html
```

同目录还有 `README.md`、`llm/test_audit.json`、`llm/bug_report.json`、`llm/bug_report.md`；有已完成下载时增加 `downloads/`。下载文件是受控收集的测试输出，与 `attach/` 的输入附件分开。

### 3.1 相对路径引用（便于迁移）

- **html 报告**引用截图：`../res/shot_0001.png`
- **html 报告**引用附件：`../attach/需求文档.pdf`
- 整个 `report/` 目录可整体拷贝迁移，相对路径保持不变，无需重写。

---

## 4. 树形链路图（两种形式）

### 4.0 层级语义（重要：目标层级，非页面导航/分支）

报告树的第一层是**明确的顶层测试目标**（`goal` 登记且无 `--parent-gid`），同级目标互为兄弟；
测试中的操作步骤、试错重试、临时子目标（`goal --parent-gid`）按层次挂在**对应测试目标**下；
未归属任何目标的准备操作（init、导航设置）归入「会话准备」节点。

- 页面导航（菜单A > 菜单A1 > 页面C）是步骤明细的**单独一列**，**不是分支**；
- `--branch` 仍可用于标记嵌套流程（弹窗/审批流），但树形主结构以目标层级为准。

注意区分**报告树（目标层级）**与 **Wiki 目录层级（大类→小类→卡片）**：
- 报告树按测试目标组织（本文 4.0）；
- Wiki 卡片按 `tech_fingerprints/<tech_key小类>/<经验>.md`、`projects/<系统>/flows/<经验>.md` 三层存放（见 wiki-guide.md）。

### 4.1 树形链路（HTML 可折叠树）

报告内为可点击折叠/展开的目标层级树（4.0 语义），节点旁标注变化或重复记录：

| 分叉类型 | 标签 | 识别依据 |
| --- | --- | --- |
| 页面跳转 | `[跳转]` | 同一步记录到操作前后 URL 变化 |
| 新标签页 | `[Tab]` | 该操作观察到新的受信页面 |
| 重复记录 | `[重复记录]` | 同目标内相同操作和描述出现超过两次，不代表已证实试错 |

- 步骤行格式：`#序号 操作: 详情 〔目的〕 〈导航面包屑〉 [分叉标签]`；
- 元素操作带可读描述（如「登录」「查询」），审计时看得懂点了什么。
- **树形链路与步骤明细联动**：点击树中某条步骤行，自动滚动到步骤明细表中对应行并高亮。

### 4.2 HTML：可视化树

用 HTML + 内联 CSS/JS 渲染可交互的树形图（可折叠/展开目标与步骤），节点可点击查看对应证据（📷截图 + 📋元素文本）。**目标层级嵌套展示，分叉类型标签彩色高亮（[跳转]绿 [弹窗]橙 [试错]黄）**；步骤行带目的〔橙色〕与导航〈紫色 monospace〉。

**样式与交互（VT 风格重设计）**：
- 顶部深蓝实底吸顶导航栏（topbar）展示会话 ID / 生成时间 / 步骤数 / 目标通过率 chips；
- 内容全宽 `main` 容器（无两侧留白），卡片式圆角表格（表头浅灰、行 hover 高亮、末行无分隔线）；
- 树形节点 hover 高亮、折叠箭头旋转动画；
- 接口弹窗（api-modal）深蓝实底头部 + 方法/HTTP 状态徽章，展示 curl/请求头/Query/Body/响应头/响应体，主体可滚动（`overscroll-behavior: contain`，弹窗内滚动不带动主页面）；
- 证据列：📷截图 与 📋元素 图标横向排列（`white-space: nowrap`，无文字）；
- 操作列：操作类型后内联标注元素名称（如 `点击 「查询」`）；
- 接口行：每个接口带「直接」（发起时刻贴近操作完成/同步调用栈发起，绿徽章）/「次生」（异步延迟发起、新文档触发、页面导航，橙徽章）徽章，可附加「导航」（document 类请求）与「心跳」（心跳/长轮询类常驻连接，已降噪）小标，并展示发起→到达耗时（duration_ms），**按发起时间正向排序**（不按直接/次生分组堆叠）；
- 右下角「回到顶部」按钮（滚动超过 300px 后显示，点击平滑回到顶部）；
- 页面路由索引分别列出来源、结果和仅记录页面，跳回同一条步骤。树中徽章区分已观测跳转、新标签页和重复记录；不按文案猜测弹窗。

---

## 5. 步骤记录（Reference 数据源）

### 5.1 记录文件

- 路径：`%TEMP%\agent_web_e2e_sessions\{session}.steps.jsonl`
- 格式：JSONL（每行一个 JSON 对象），由 `driver.py` 在执行操作时自动追加。
- 该文件属于**临时会话数据**，随 `cleanup` 一并清理（报告生成后即完成使命）。

### 5.2 单条记录字段

| 字段 | 说明 |
| --- | --- |
| `ts` | 时间戳（秒，浮点） |
| `seq` | 全局递增序号 |
| `branch` | 分支路径（如 `main`），兼容保留，树形主结构以目标层级为准 |
| `action` | 操作类型（`init`/`act:click`/`act:fill`/`js`/`check_style`/`api`/`goal`/`verify`/`shot`/`nav`/`dump_text`/`note`） |
| `detail` | 操作描述文本（元素操作带可读描述，如「点击元素 [2]「登录」」） |
| `url` | 兼容字段：记录到的页面 URL，无法观察时为空；不等于操作来源 |
| `url_before` / `url_after` / `navigation` | 动作前后观察值及变化类别；旧记录不补猜 |
| `target_element` | 操作前元素属性与临时 `dump_id`，不是稳定选择器声明 |
| `downloads` / `download_probe` | 下载事件（及状态）/探测能力；无记录不等于未发生下载 |
| `purpose` | 本步骤的目的说明（`--purpose`），报告按目标层级展示 |
| `nav` | 当前页面导航面包屑 `[菜单A, 菜单A1, 页面C]`，单独一列 |
| `gid` | 本步骤归属的测试目标编号（层级树依据；`goal`/`verify` 自动记录） |
| `element` | 操作目标元素的可读描述（如「登录」「查询」） |
| `shot` | 证据截图文件名（相对 `res/`），无则省略 |
| `dump_text` | dump 元素存档文本（相对 `res/`），与 shot 同条记录，证据列双链接 |
| `apis` | 该步骤调用的接口列表 `[{method,url,params,status,response,init_ts,duration_ms,frame_url,_kind,_nav,_noise}]`，作为步骤下的板块信息。`_kind`：`direct`（直接）/`indirect`（次生），事件级判定（发起时刻/发起 frame 信号，时间窗兜底）；`_nav`：页面导航请求；`_noise`：心跳/长轮询类常驻连接（报告标「心跳」弱化展示）；`duration_ms`：发起→到达耗时，报告展示耗时 |
| `apis_direct` | 直接接口数组——报告读取时优先于 `apis`，标「直接」绿徽章 |
| `apis_indirect` | 次生接口数组——与 `apis_direct` 配对使用，标「次生」橙徽章 |
| `api_body_file` | 超长响应体存档文件名（相对 `res/`，如 `api_0012_00_resp.txt`）——响应体超过 20KB 时完整落盘，记录内只留 2KB 预览 + 本引用，报告弹窗显示「📄 查看完整响应体」链接 |
| `req_body_file` | 超长请求体存档文件名（相对 `res/`）——同上，报告弹窗显示「📄 查看完整请求体」链接 |
| `shot_skipped` | 上一张就绪截图与当前同页指纹一致时主动跳过，不等于缺证据 |
| `shot_readiness` | 截图就绪状态（`status`、`mode`、`captured`，按需含文档/iframe/指定元素结果及截图时 URL）。`timeout`、`unknown`、`target_missing` 的截图只用于现场诊断；`capture_failed`、`page_unavailable` 无有效截图；旧记录无此字段时就绪未知 |
| `action_outcome` | `source_closed_action_unconfirmed` 表示点击期间源页关闭且找到了受信新页，但点击返回结果未确认，不会重放操作 |
| `toast` | 操作后**即时捕获**的可见提示文本（需求 2.2；等稳定等待后再取已关闭） |
| `toast_shot` | 提示即时取证截图文件名（相对 `res/`，如 `toast_20260920_185232_1234.png`）；报告证据列显示 🔔 |
| `pending_api` | 超阈值未响应的业务接口 URL 列表（需求 1.2）；报告显示「⚠ 接口超阈值未响应（N）」并悬停展示 URL |

### 5.2.1 步骤细分强制规约（审计约束力）

- **每个实际操作子项必须单独记录**：点击、输入、提取、校验、接口调用等，不得合并成一个大步骤。
- **页面 URL 必须每个步骤都记录**：所有操作步骤（点击/输入/js/提取/校验）都必须携带当前页面 URL；`goal`/`verify` 也会自动补上当前页面 URL。
- 记录步骤实际观察到的 URL；连接失败等情况标为未知，禁止编造或从相邻步骤推断来源。

### 5.2.2 接口调用捕获（步骤下的板块信息）

- 每个操作步骤会自动捕获该步骤触发的接口调用（方法、**完整 URL**、入参、状态、**请求头/响应头/响应体**），作为**该步骤下的板块信息**展示，而非独立章节。
- 捕获机制：**Playwright context 级网络捕获**（`context.on("response")`，自动覆盖 context 内所有 page 含新开 tab，请求头/响应头/响应体完整）+ 页面内 JS hook 兜底。
- **超长内容完整存档（不截断）**：响应体/请求体超过 20KB 时，完整内容落盘为独立证据文件 `res/api_{seq}_{idx}_{resp|req}.txt`，步骤记录内只保留 2KB 预览 + 存档文件引用（`api_body_file`/`req_body_file`）；报告接口弹窗显示「📄 查看完整响应体/请求体」链接，点击打开存档文件。页面 HTML 兜底填充同理。
- **起始页接口**：浏览器启动 `about:blank` 空白页，用 Playwright `goto()` 导航到起始页，context 捕获从导航开始生效，避免浏览器加载空窗期接口丢失。
- **新开 tab**：context 级监听自动覆盖新 tab，无需轮询 CDP `/json` 重连。
- **接口排序**：每个接口带调用时间戳 `ts`，报告内按调用时间正向排序（不按直接/次生分组堆叠），每个接口保留其直接/次生徽章。
- **网络证据按发起方隔离**：上下文和页面监听仅匹配已观察到的请求对象；发起页面、frame 及其祖先须受信，来源不明不采集。受信页面发起的跨域 XHR/Fetch 仍可作为接口证据；Document 请求的目标也须命中白名单。截图和网络证据过滤并不阻止浏览器自行发出的网络请求。
- 接口区分：新会话记录为单份 `apis` 数组（每条自带 `_kind`，事件级判定：发起时刻贴近操作完成→直接，异步延迟/新文档发起→次生）；旧会话为 `apis_direct`/`apis_indirect` 双数组（读取时优先，作为权威分类）。
- 也可用 `api` 命令手动捕获当前页面已触发的接口。
- 报告步骤明细中，每个步骤下方会展示其调用的接口（`[GET] https://... (status=200)` + 入参），点击行弹出完整详情（curl/请求头/Query/Body/响应头/响应体）。

### 5.3 目标层级（gid）规则

- `goal` 登记后自动成为**当前生效目标**，后续 `dump`/`act`/`js`/`api` 步骤自动归属其下（记录 `gid`）；
- 临时子目标/试错目标用 `goal --parent-gid N` 挂到父目标下，形成层级；
- 每次 `verify` 保留独立的步骤序号；目标状态反映最后一次校验，历史证据不会被覆盖。完成当前目标后回父目标；无父目标则回到未归属状态。
- 也可显式指定归属：`api --under-gid N`；
- 未归属任何目标的步骤（init、导航设置）归入「会话准备」节点。

---

## 6. 证据截图（Reference）

### 6.1 捕获方式

- 在 `act` / `js` / `check_style` / `dump` / `verify` 操作后**自动捕获**当前页面截图作为证据（无需手动 `--shot`）。
- 截图保存到临时目录 `%TEMP%\agent_web_e2e_sessions\shots_{session}\`，报告生成时复制到 `report/res/`。
- **截图由 Python 的 Playwright/CDP 库在本地生成 PNG，LLM 不识别图片内容，零 Token 消耗。**
- **分档等待（WAIT_NONE/LOCAL/NAV）**：首次截图、观察到 URL 变化、识别到新标签页或本地探测未就绪时走导航档。导航档等待文档加载、可见内容和资源 500ms 无新增，再检查业务子 iframe；本地档复用原有 400ms UI 动画预算。Toast 即时截图仍不等待；不使用 `networkidle`。
- **超时现场与就绪证据分离**：等待预算用完仍可保留受信页现场，但不把白屏、加载中或目标不可见的截图当作稳定证据。明确的 `--evidence` 在页面等待后定位并有界重试。就绪表示可观察信号满足，不等于业务预期已验证。
- **截图去重（需求 1.4）**：`dump` 前比对页面指纹（URL + 可见元素（含表单 `value`）+ 正文前缀），相同则**跳过截图**并记 `shot_skipped=True`（元素清单与接口采集仍保留）。
- **超阈值即取证（需求 1.2）**：业务接口在飞超过阈值（click 1000ms / 本地 700ms）→ 记 `pending_api`（URL 列表）并立即结束等待；心跳/长连接不计入静默判定。
- **Toast 即时取证（需求 2.2）**：操作后立即探测可见提示，命中即 `WAIT_NONE` 截图并记 `toast` / `toast_shot`。
- **顶部标注条**：截图前自动在页面顶部注入红色标注条（`#步骤号 | 导航: xxx > yyy | 目的: xxx`），截图后移除；审计时一眼定位截图对应的步骤。
- **元素高亮**：`act` 操作前自动将目标元素滚动到视口中心并加红色描边，截图肉眼可见点了哪里，截图后恢复原样式。
- **定位到验证对象**：截图前若指定目标元素，用 Playwright `scroll_into_view_if_needed()` 滚动到该元素，确保验证对象可见后再截图（滚动滚轮/打开弹窗/切换页内 tab 由调用方先完成）。
- **元素存档**：`dump` 除截图外，将元素同步存档为 `dump_{seq:04d}.txt` 文本证据（截图看不见的 DOM 信息可审计、可搜索），报告证据列同时展示 📷截图 + 📋元素。

#### 后台截图实现细节

截图用 **Playwright 原生 `page.screenshot()`**（直接绑定 page 对象，页面跳转后自动跟随当前内容），CDP `Page.captureScreenshot` 仅作兜底。

**关键注意事项**：标签页**未被激活**时其合成器不产出新帧，Playwright 截图（默认 `fromSurface=true`）会一直等帧而阻塞；`bring_to_front()` 后耗时显著下降。因此**截图前必须先激活标签页**：

```python
cdp.send("Emulation.setFocusEmulationEnabled", {"enabled": True})
cdp.send("Emulation.setVisibleSize", {"width": 1366, "height": 850})
cdp.send("Page.bringToFront")
cdp.send("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": True, "fromSurface": False})
```

- `fromSurface: false` 从内存表面捕获、不依赖新帧，可作兜底；但实测该路径**不稳定**（同一会话出现 0.13s 与 159s 的极端方差），故仅作有界兜底；主路径为 `bring_to_front()` + Playwright 截图（`timeout` 收敛至 3000ms）。
- 截图前后复检顶层页面白名单；页面越界时不保存该截图。截图是浏览器合成视口，不会自动遮罩授权页面内嵌的第三方内容。

### 6.2 命名

- 截图按 `shot_{seq:04d}.png` 命名，与步骤记录中的 `seq` 对应，保证可追溯。

---

## 7. 报告内容结构（VirusTotal Behavior 风格）

### 7.1 整体架构与布局
采用仿 **VirusTotal Behavior 标签页** 交互布局，兼顾人类可视化审阅与机器/Agent 结构化消费：
- **顶部 Topbar**：深蓝底色实底导航，展示会话 ID、时间戳、总步骤数、目标通过数与缺陷数。
- **左侧 Sticky 导航栏 (Navigation Sidebar)**：
  - 各版块直达锚点，附带实时统计 Badge（缺陷存在时醒目标红）。
  - 内置 Scrollspy 滚动监听，随页面滚动自动高亮当前可视模块。
- **右侧 VT 卡片流 (Cards)**：
  1. **会话总览 (Overview)**：五宫格指标卡（浏览器、白名单前缀范围、执行步骤数、网络请求总数、目标通过率）。
  2. **测试目标与校验结果 (Goals & Results)**：目标预期与实际结果比对表。
  3. **链路执行树 (Execution Tree)**：可折叠目标层级树，点击步骤行高亮联动到审计流水。
  4. **步骤明细审计流水 (Audit Timeline)**：
     - **完整线性流水保留作为审计核心基础**（序号、目标、导航、操作、目的、详情/接口、URL、证据）。
     - 支持 Action 类型药丸过滤（全部/点击/输入/提取/校验/JS/初始化）与即时模糊搜索框。
     - 证据列横向平铺 📷/📋 图标；内嵌直接/次生接口微标，点击查看详情。
  5. **网络通讯 (Network Communications)**：集中汇总整个会话中触发的全部 HTTP 请求（触发步骤、直接/次生时序属性、方法、URL、状态码、定位跳转），点击请求行弹出报文详情。
  6. **缺陷跟踪 (Bug Tracker)**：校验失败目标的实际现象汇总。
  7. **经验知识沉淀 (Sedimented Knowledge)**：本次沉淀至 Wiki 的经验卡片索引。
  8. **测试附件 (Attachments)**：关联附件下载入口。
- **机器友好数据注入**：底部内嵌 `<script type="application/json" id="__REPORT_DATA__">`，包含完整的结构化 session、meta、goals、steps、network_apis 等数据，CI/CD 或下游 Agent 可直接提取。

### 7.2 模块结构概览

```
[VT Topbar] 会话 ID | 时间戳 | 步骤总数 | 目标通过状态 | 缺陷计数
-----------------------------------------------------------------------------------------
[Sticky Sidebar]                      [Main Content Cards]
- 会话总览          [INFO]    -->   Card 1: 会话总览 (Overview 五宫格)
- 测试目标与结果    [Count]   -->   Card 2: 测试目标与校验结果 (Goals & Results)
- 链路执行树        [Count]   -->   Card 3: 链路执行树 (Execution Tree)
- 步骤明细审计流水  [Count]   -->   Card 4: 步骤明细审计流水 (Audit Timeline)
                                              [过滤药丸] [即时搜索框]
                                              | 序号 | 目标 | 导航 | 操作 | 目的 | 详情/接口 | URL | 证据 |
- 网络通讯 HTTP     [Count]   -->   Card 5: 网络通讯 (Network Communications 全局接口汇总)
- 缺陷跟踪          [Count]   -->   Card 6: 缺陷跟踪 (Bug Tracker)
- 经验知识沉淀      [Count]   -->   Card 7: 经验知识沉淀 (Sedimented Knowledge)
- 测试附件          [Count]   -->   Card 8: 测试附件 (Attachments)
-----------------------------------------------------------------------------------------
[Data Contract] <script id="__REPORT_DATA__" type="application/json">{ ...完整结构化数据... }</script>
```

---

## 8. 测试目标与 Bug 判定（Reference）

### 8.1 测试目标落盘

- 测试开始前，用 `driver.py goal` 命令登记测试目标与预期，落盘到 `%TEMP%\agent_web_e2e_sessions\{session}.goals.json`。
- 每条目标有唯一编号（#1、#2...）。

### 8.2 Bug 判定

- 执行到对应步骤后，用 `driver.py verify --gid N --pass/--fail` 校验目标是否符合预期。
- **不符合目标与预期的，一律判定为 Bug**，最终 report 的『Bug 列表』章节记录。

### 8.3 禁止在测试中修复 Bug（强制）

- 测试过程中发现 Bug，**严禁直接修改被测系统源码/配置来修复**（即使环境中存在源码）。
- 正确做法：用 `verify --fail` 记录 Bug，继续完成剩余测试流程，最终在报告中汇总 Bug 列表。
- 修复动作应交给开发人员，测试人员只负责**发现、记录、复现**。

---

## 9. 清理边界（重要）

| 对象 | 是否清理 | 说明 |
| --- | --- | --- |
| `%TEMP%\agent_web_e2e_sessions\profile_*` | ✅ 清理 | 浏览器 profile 残留 |
| `%TEMP%\agent_web_e2e_sessions\*.json` | ✅ 清理 | 会话 meta |
| `%TEMP%\agent_web_e2e_sessions\*.steps.jsonl` | ✅ 清理 | 步骤记录（报告已生成） |
| `%TEMP%\agent_web_e2e_sessions\*.goals.json` | ✅ 清理 | 测试目标记录（报告已生成） |
| `%TEMP%\agent_web_e2e_sessions\*.wiki.json` | ✅ 清理 | 经验沉淀记录（报告已生成） |
| `%TEMP%\agent_web_e2e_sessions\*.wiki_draft.json` | ✅ 清理 | 候选经验暂存（已 commit） |
| `%TEMP%\agent_web_e2e_sessions\shots_*` | ✅ 清理 | 截图临时目录（已复制到 res） |
| **`<指定目录>/report/`** | ❌ **不清理** | 交付物，长期保留 |
