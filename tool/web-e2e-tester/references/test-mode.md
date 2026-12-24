# 测试模式流程（Test Mode）

> 本文件是 web-e2e-tester 技能**测试模式**的完整主流程（自 SKILL.md 差分迁出）。
> 模式分叉判断与共享铁律见 SKILL.md；命令细节见 `references/commands.md`。

## 端到端主流程（总览）

```
[发起测试任务]
   │
   ▼
① 环境自检      check_env.py（无毒自检，确认 READY）
   │
   ▼
② 参数绑定      init（动态 session / 浏览器 / 前缀 / 起始页）
   │
   ▼
③ Wiki 定位      probe（识别技术栈 + 标记经验索引，不注入全文）
   │              └─ 遇复杂场景 → lookup --keyword 按需查询
   │
   ▼
④ 目标登记      goal（登记测试目标与预期，落盘）
   │
   ▼
⑤ 执行          dump / act / js / api / check_style（记录步骤+URL+接口）
   │              ├─ 遇阻碍 → 试错（steps.jsonl 自动记录）
   │              └─ 校验目标 → verify --pass/--fail（fail 记为 Bug）
   │
   ▼
⑥ 复盘          wiki postmortem（评估试错）→ wiki commit（列出待审草稿，不写卡、不清空）
   │              └─ 需要持久化时：逐条 review → review-body（合理候选）→ review-decision → gated write
   │
   ▼
⑦ 报告          report（html 交互式，含目标/Bug/附件/沉淀经验，接口点击弹窗）
   │
   ▼
⑧ 清理          close → cleanup（回收磁盘，报告保留）
```

**Agent 必须严格按此顺序执行**，每阶段完成后再进入下一阶段。

> **⚠️ 串行铁律（强制）**：所有 `driver.py` 命令**必须逐条串行执行，严禁在同一轮并行/批量发起多条命令**。`steps.jsonl`/`goals.json` 等会话文件是共享读写资源，并行调用会产生并发写冲突，导致步骤记录损坏、patch 失败、目标记录丢失。每条命令等上一条返回后再发下一条。


---

## 阶段 0：强制本地环境无毒自检

在任何测试开始前，必须先在终端执行探测脚本：

```bash
python scripts/check_env.py
```

- 若 `playwright_installed: false`，**绝对禁止自主执行 pip install**。
- 必须明确向用户出示：官方 PyPI 链接 (https://pypi.org/project/playwright/)、待安装包名及操作目的，在**获得用户明确授权（同意/允许）后**方可安装。
- **获得授权后**执行 `pip install playwright`（仅装 Python 包本体，含 pyee/greenlet 小依赖）。**严禁执行 `playwright install` 下载浏览器内核**——driver 通过 CDP (`connect_over_cdp`) 直连本机 Edge/Chrome，下载内核纯属浪费 300MB+ 磁盘。
- 安装后重跑 `check_env.py` 确认 `status: "READY"` 方可进入阶段 1。
- 输出字段 `session_residue` 非 0 时，表示临时目录存在历史会话残留（close 后 profile 目录会遗留，单个 80~90MB），可在启动前顺手执行 `python scripts/driver.py cleanup` 回收磁盘。

---

## 阶段 1：用户意图与参数动态绑定规则

在初始化测试前，必须解析或通过交互确认以下参数，**严禁使用任何固定写死的值**：

| 参数项 | CLI 标志位 | 参数来源与决策规则 |
| --- | --- | --- |
| **会话标识** | `--session` | **必须动态生成**！格式为：`<业务简写>_<随机4位字符或时间戳>`（如 `login_7x2a`、`crm_171923`）。**严禁使用 "case_01"、"test" 等静态硬编码**，防止并发冲突！ |
| **浏览器路径** | `--browser-path` | 依据用户指定：1. 用户选 Edge → 填 `edge`；2. 用户选 Chrome → 填 `chrome`；3. 用户输入自定义/PE便携路径 → **原样透传用户给出的绝对路径**（如 `/path/to/chrome` 或 `C:\path\to\chrome.exe`）。跨平台自动匹配默认安装路径。 |
| **受信任前缀** | `--prefixes` | 从用户明确授权的 URL 提取，可传多个（空格分隔）。同一协议、主机下，**用户省略端口时不限端口**；用户显式写出端口时精确匹配该端口。路径按段边界匹配，不合并为更宽范围。 |
| **起始页面** | `--start-url` | （可选）用户指定的起始 URL 必须命中受信任前缀；未指定则默认打开首个前缀。 |
| **项目代号** | `--project` | （可选，Wiki 用）从任务上下文提取（Git 仓库名/项目代号），用于 Wiki 业务经验匹配。 |
| **前端响应捕获** | `--hook-messages` | （init 可选）开启后操作前自动挂钩 UI 库消息方法，闪现过快的校验提示记入步骤 msgs 字段并随命令回显「前端响应」。默认关闭。 |

**启动汇报**：准备就绪后，在正式执行前输出如下汇报内容

- session：本次测试生成的 session
- browser：本次测试所启动浏览器 pe 程序的决定路径
- prefixes：本次测试 url 收敛后的最终前缀合集
- start：本次测试用户指定的初始页面 url，或默认要打开的 url
- project：本次测试关联的项目代号（Wiki 用，可选）

---

## 阶段 2：启动并绑定测试实例

```bash
python scripts/driver.py init \
  --session "{DYNAMIC_SESSION_ID}" \
  --browser-path "{RESOLVED_BROWSER_PATH}" \
  --prefixes "{USER_PREFIX_1}" ["{USER_PREFIX_2}" ...] \
  [--start-url "{OPTIONAL_START_URL}"]
```

- 浏览器启动 `about:blank` 空白页，用 Playwright `goto()` 导航到起始页，确保起始页加载期接口从导航开始即被捕获（避免浏览器加载空窗期接口丢失）。

---

## 阶段 3：Wiki 定位与索引初始加载（Prefetch，严格分层）

> **Read-before-write is mandatory**: At startup and before any non-trivial operation family that could reuse prior knowledge, search the technical and project-business domains. Candidate summaries come from `index.json`; open only plausible bodies by exact indexed path.

> **默认必须查 Wiki**：测试开始时不能只做框架探针然后跳过知识库，也不能假设一个命令已经看过业务流程。应在受信页面稳定后识别技术指纹，并按以下流程分别核对通用技术经验和项目业务流程。

> **加载语义（强制，两步严格分层）**：
> 1. **时机**：起始页**加载完成稳定后**（`document.readyState=complete` 且网络资源 500ms 无新增，最多 4s 兜底）执行**探针**（probe 内置稳定等待，无需额外 sleep）——此步只产出**计算框架指纹**；
> 2. **AI 识别到对应计算框架后**，才加载**匹配小类（tech_key）的经验索引条目**（仅标题/现象）——**绝不是全量内容**：无关小类一律不加载、卡片正文一律不注入（正文仅在复杂场景用 `lookup --keyword` 按需查询单张卡片）。
>
> **上下文预算（防全量注入）**：`probe` 实测约 1 KB；`lookup --keyword` 受 `LOOKUP_MAX_CARDS=3` / `LOOKUP_MAX_CHARS=4000` **技术路+业务路共享预算**约束，按命中打分降序取最相关者，并剥离「关联经验」双链节；超预算只提示省略。宽泛词（`el`/`弹窗`）实测从 32 KB 降至 3~4 KB。

```bash
```bash
# Fingerprint plus lightweight startup summaries
python scripts/driver.py wiki --wiki-cmd probe --session "{SESSION}" --project "{PROJECT}"

# Cross-domain metadata comparison using specific task and observed-symptom terms
python scripts/driver.py wiki --wiki-cmd review --session "{SESSION}" --project "{PROJECT}" --wiki-terms "{TARGET}" "{OBSERVED_OBSTACLE}" "{EXPECTED_RESULT}"

# Read one plausible candidate only, by the exact rel/path returned above
python scripts/driver.py wiki --wiki-cmd review-body --session "{SESSION}" --file "{EXACT_INDEX_REL_PATH}"
```
```

- `probe` fingerprints the runtime and shows lightweight technical summaries plus the supplied project's business summaries. It is not a full-corpus business check.
- `wiki review` compares metadata summaries across technical cards and all project-business cards (or the specified project). With an unknown project, explicitly report that project matching is not scoped.
- Search every non-trivial obstacle before acting; one broad zero-result query is not enough. Use specific target + observed symptom + outcome terms, narrow/split keywords, and inspect the returned category/path, lifecycle and confidence.
- Summaries are not body review. Open only plausible exact-path cards with `review-body`, then validate their context, assumptions, state and evidence. Do not bulk-load `wiki/`.
- After the full procedure in `wiki-testing-discipline.md`, record the explicit write decision through `wiki review-decision`. Index changes invalidate that record. This local JSON check detects stale/mismatched workflow only; it cannot authenticate who reviewed a card.

---

- **Wiki domain check is mandatory**: after `probe`, run `wiki review` with specific target/obstacle/result terms across technical and all business-project index summaries. Use `review-body` on exact plausible paths only. A probe/lookup hit is not proof that the body was read, verified, or applicable.

### Wiki reuse/write gate (mandatory)

Persistent Wiki writing requires a current session review receipt. Use `wiki review-decision` with the comparison JSON and choose exactly `new` or `update`; `update` must name the exact existing path whose body was reviewed. For `new`, review every plausible candidate body and explain why neither technical nor business cards fit. Distinguish technical mechanism from business flow; do not duplicate one solution into both domains. `note` only drafts, `commit` cannot bypass the gate, and `postmortem --auto-write` is suggestion-only. Never label expected behavior or an unverified guess as reusable evidence. Full enforcement boundary and command field examples: `wiki-testing-discipline.md`.

**执行前，必须先把测试目标与预期结果登记落盘**，测试结束后随 cleanup 清除。

```bash
# 登记一条测试目标/预期（可多次调用，编号自动递增）
python scripts/driver.py goal --session "{SESSION}" --title "登录功能" --expected "输入正确账号密码后应成功进入首页"
```

- 目标记录落盘到 `%TEMP%\agent_web_e2e_sessions\{session}.goals.json`（临时数据，cleanup 时清除）。
- 每条目标有唯一编号（#1、#2...），后续用该编号校验。

---

## 阶段 5：执行自动化操作

### 5.1 交互操作（必须全程传递当前生成的同一 SESSION_ID）

```bash
python scripts/driver.py dump --session "{SESSION}"          # 观察受信页面（自动稳定等待+截图+元素存档📋；同页无变化自动跳过截图）
python scripts/driver.py act --session "{SESSION}" --action click --id {ELEMENT_ID} --purpose "提交登录表单"
python scripts/driver.py act --session "{SESSION}" --action fill --id {ELEMENT_ID} --text "{INPUT_CONTENT}" --purpose "填写账号"
python scripts/driver.py check_style --session "{SESSION}"   # 盒模型量化检查
python scripts/driver.py tabs --session "{SESSION}"         # 多业务Tab切换时
python scripts/driver.py tabs --session "{SESSION}" --switch tab_0   # 切换默认焦点页
python scripts/driver.py js --session "{SESSION}" --code "{JS_CODE}" --purpose "提取表格数据"
python scripts/driver.py js --session "{SESSION}" --code "{JS_CODE}" --evidence "text:目标证据文本" --purpose "取证：定位证据到可见再截图"
python scripts/driver.py api --session "{SESSION}" --note "登录接口"   # 捕获接口
python scripts/driver.py api --session "{SESSION}" --filter 关键词 --last 10   # 回查历史已捕获接口（只读）
python scripts/driver.py upload --session "{SESSION}" --files "temp/a.pdf"   # 文件上传（支持多文件/选择器/filechooser）
python scripts/driver.py nav --session "{SESSION}" --nav "菜单A > 子菜单A1 > 详情页"   # 设置页面导航面包屑（记录轻量导航步骤）
```

> 核心交互规约（白名单、生命周期、跨域 iframe 授权等）见 `references/core-rules.md`；
> 具体组件交互技巧（下拉/级联/日期/菜单/iframe 等"怎么点"类经验）**一律查 Wiki**：`wiki lookup --keyword "组件名"`，无则按沉淀标准入库。

**观察与命令输入增强**：`dump` 默认输出与编号兼容；需要更多语义时可用 `dump --deep` 查看 ARIA/几何诊断。`act --deep` 只报告疑似遮挡，不自动关浮层或改变原动作。共享 Toast 观察优先识别 ARIA/live-region，test 的 Vue hook 仍可并用，proto toast 仍写入原状态卡 schema。

`js` 的代码来源必须四选一：`--code`、`--code-file`、`--code-stdin`、`--code-base64`，最大 1 MiB UTF-8；`--code-kind legacy` 保持历史包装，显式 `expression`、`body`、`function` 用于跨 shell 稳定输入。无论来源如何，页面 JS 仍通过 session 白名单守卫。

**步骤目的（--purpose，强制）**：`act`/`js`/`check_style`/`api` 必须携带 `--purpose "本步目的"`，报告按目标层级展示目的；缺省时自动归属当前生效目标（`goal` 登记后自动切换，`verify` 完结后自动切回父目标）。

**页面导航面包屑（nav，单独一列）**：进入新页面时用 `nav --nav "菜单A > 菜单A1 > 页面C"` 设置（同时记录一条轻量导航步骤，审计可见切页时机）；`dump` 也会自动探测 el-breadcrumb/ant-breadcrumb 更新。导航是报告的**单独一列**，不是分支。

**截图取证自动化（防白板/防看不懂/防白等）**：`dump`/`act`/`js`/`verify` 按**分档等待**自动截图取证：
1. **等待分档（WAIT_NONE / WAIT_LOCAL / WAIT_NAV）**——不再“任何截图都等 4s”：
   - `WAIT_NAV`（导航/新开 tab）：等 `readyState=complete` + 网络资源 500ms 无新增 + 业务子 iframe 就绪（上限收紧至 2.5s）；
   - `WAIT_LOCAL`（**默认**，本地交互：输入/下拉/勾选）：**不做资源轮询、不等子 iframe**，仅单次 `evaluate` 等 UI 动画收尾（有界 400ms）；页面未就绪（如导航后立即 dump）自动升级为导航级等待；
   - `WAIT_NONE`：立即截图（Toast 等时效取证）。
2. **截图提速根因（重要）**：非激活标签页的合成器不产出新帧，Playwright 截图（`fromSurface=true`）会一直等帧而阻塞（实测 1.7~5s 甚至 30s 超时）。**截图前必须 `page.bring_to_front()` 激活标签页**（实测同一截图降至 0.12~0.19s）。权衡：会抬高测试窗口（可视巡检场景可接受）。
3. **截图去重（需求 1.4，全命令统一）**：**所有**截图命令（`dump`/`js`/`check_style`/`act`/`verify`）统一走 `capture_shot_dedup`，截图前计算页面指纹（URL + 可见元素（含表单 `value`）+ 正文前缀）：
   - **只读命令**（`dump`/`js`/`check_style`）**启用去重**：与上次实际截图指纹相同 → **跳过截图**并记 `shot_skipped=True`（元素清单与接口采集仍保留）。**同一页面无操作、无输入、可观察元素无变化时不再反复截图**（诊断类 `js` 命令尤甚）。
   - **动作/结论证据**（`act`/`verify`）**不去重**：每步都要独立截图，保证动作与结论有专属证据。
   - 指纹状态**跨命令共享**（`last_shot_fp` 存于会话 state）：任何命令实际截图后都会更新指纹，避免后续只读命令拿旧指纹误判“有变化”。
4. **证据定位（强制，防“截了但看不到”）**：截图只截**当前视口**，目标证据可能在列表末页/视口外，截图中看不到。传 `--evidence` 时先定位 → 滚动到视口中心 → 红框+浅黄底高亮 → 校验可见性，再截图：
   ```bash
   # 支持四种定位表达式
   python scripts/driver.py js --session "{SESSION}" --evidence "text:张三涉嫌处罚事项测试-1案" --code "..." --purpose "取证：新立案记录在列表可见"
   python scripts/driver.py dump --session "{SESSION}" --evidence "css:.el-table__body-wrapper tbody tr" --purpose "取证：列表区域"
   python scripts/driver.py act --session "{SESSION}" --action click --id 8 --evidence "text:查询结果" --purpose "点击查询并取证结果"
   ```
   - 表达式：`css:<选择器>` / `text:<文本>`（优先精确匹配的最小元素）/ `<data-agent-id>` / 裸文本；
   - 定位结果记入步骤 `evidence` 字段（`found`/`how`/`inViewport`/`top`/`bottom`/`text`），**定位失败不阻断主流程**，仅回报 `found=false` 供审计；
   - **传 `--evidence` 时强制截图**（高亮是视觉变化、不进指纹，若仍走去重会“定位了却不截图”）；
   - **列表类证据**：先用查询条件缩小范围 + 翻页定位到记录所在页，再 `--evidence` 定位该行（不要只截当前页）；
   - 高亮仅用于本次取证，截完即清除，不污染被测页面。
5. **接口超阈值未响应即取证（需求 1.2）**：等待业务接口静默时，若请求在飞超过阈值（click 1000ms / 本地 700ms）仍未完成，判为 `pending` 并**立即结束等待**、记录 `pending_api`（URL 列表），截图即该时刻取证；心跳/长连接不计入静默判定。
6. **Toast 即时取证（需求 2.2）**：操作后**立即**（不等接口/稳定等待）探测可见 Toast/提示，命中即用 `WAIT_NONE` 即时截图，并记录 `toast` 文本 + `toast_shot` 文件名——提示通常数秒自动关闭，等稳定等待后再截只会截到空页。探测采用**双通道**：操作后 0.2s 短窗首探 + 接口静默等待的每轮 tick 复用（`on_toast` 回调，仅触发一次），避免为等提示白付固定时长。
7. **单步耗时构成（本地交互实测 ~2.6s）**：CDP 连接与进程启动 ~1.2s（每条命令一次，固定开销）+ 操作与接口静默 ~0.7s + 截图 ~0.6s。整页 HTML 兜底（`fill_document_bodies`）**仅在确有 document/当前 URL 请求缺响应体时才调用** `page.content()`（重页可达 0.9s/次），避免每步白付。
8. **元素高亮**：`act` 操作前自动滚动元素到视口中心 + 红色描边，截图肉眼可见点了哪里；
9. **顶部标注条**：截图顶部自动叠加 `#步骤号 | 导航: xxx > yyy | 目的: xxx`，审计时一眼定位；
10. **元素存档**：`dump` 的元素同步存档为 `dump_NNNN.txt` 文本证据（截图看不见的 DOM 信息可审计、可搜索），报告证据列同时展示 📷截图 + 📋元素 + 🔔提示取证。
11. **截图时机纪律**：`act` 点击后若触发 SPA 路由切换/数据加载，截图可能早于首帧渲染（截到 loading/骨架屏）。**关键操作后应再 `dump` 一次确认页面内容已就绪**，以 dump 的元素清单为准；截图仅作辅助证据，不单独作为“页面已加载”的判据。

> **⚠️ 截图仅作人类审计证据，严禁引入“让模型读图识别”的机制**：Agent 的一切判断（元素是否存在、页面是否就绪、证据是否命中）**一律走 DOM 文本探针**（`getBoundingClientRect` / `innerText` / `scrollIntoView`），截图不参与模型推理。证据定位结果只回报**结构化短字段**（`found`/`inViewport`/`text` 截断 120 字符），避免把图片或长文本塞进上下文导致 Token 膨胀。

**接口捕获（含响应体）**：每个操作步骤自动捕获该步骤触发的接口调用（方法、**完整 URL**、入参、状态、**请求头/响应头/响应体**），作为该步骤下的板块信息展示。接口按两类分组标注：
- **直接**：元素直接绑定的操作事件，触发后**直接调用**的接口（可能有多个，即点击同步调用栈内发起，如点击「查询」→ `/api/search`）；
- **次生**：元素操作只触发新的 DOM 加载（跳转/弹窗/懒加载），**不涉及直接接口调用**，接口由新的 DOM 调用（如页面跳转后的 sugrec/pcsearch、弹窗打开后的弹窗数据接口）。

**接口捕获机制（Playwright 官方 API）**：用 `context.on("request") + context.on("response")` 双监听做 context 级网络捕获，自动覆盖 context 内所有 page（**含新开 tab**），请求头/响应头/响应体完整，无需手动解析 CDP 协议。request 监听记录**请求发起时刻（init_ts）与发起 frame**，response 到达后配对出 `duration_ms`（发起→到达耗时）。
- **起始页接口**：浏览器启动 `about:blank` 空白页，用 Playwright `goto()` 导航到起始页，context 捕获从导航开始生效，避免浏览器加载空窗期接口丢失；
- **新开 tab**：context 级监听自动覆盖新 tab，无需轮询 CDP `/json` 重连；
- **直接/次生事件级判定**：`mark_api_kind` 按 `init_ts`（发起时刻）/`frame_url`（发起文档）信号判定，时间窗仅作兜底——同步发起但响应慢（如 800ms）仍判直接，异步延迟发起判次生，新 tab 文档发起判次生（新文档信号优先于时间容差）；
- **接口排序**：每个接口带调用时间戳 `ts` 与 `init_ts`，报告内按发起时间正向排序（不按直接/次生分组堆叠），每个接口保留其直接/次生徽章；
- **页面内 hook（在飞统计/兜底日志）**：`API_HOOK_JS` 维护 `window.__net`（业务接口在飞统计，供静默判定与超阈值取证）与 `window.__apiLog`（兜底日志），以 `__apiHookV` 版本号做幂等注入。**维护约束：任何修改该 hook 逻辑的改动都必须同步递增 `__apiHookV`**，否则已注入页面会命中 `already` 守卫而继续使用旧逻辑。
- **截图目标**：解析为新开 tab（而非旧页），确保截图/元素提取跟随实际跳转后的页面。

### 5.2 校验目标（执行到对应步骤后）

```bash
python scripts/driver.py verify --session "{SESSION}" --gid 1 --pass --actual "成功进入首页"
python scripts/driver.py verify --session "{SESSION}" --gid 2 --fail --actual "点击登录后报错 500"
```

- `--pass` / `--fail` 二选一，必须指定。
- **不符合目标与预期的，一律判定为 Bug**，最终 report 的『Bug 列表』章节会记录。
- `verify` 完结目标后自动切回其父目标（层级树回退）。

#### 测试目标层级（goal --parent-gid）

明确的顶层测试目标是报告树的第一层；测试中的临时试错目标/新增子目标用 `--parent-gid` 挂到对应父目标下：

```bash
# 顶层目标（报告树第一层，同级目标互为兄弟）
python scripts/driver.py goal --session "{SESSION}" --title "登录系统" --expected "进入首页"

# 临时子目标/试错目标：挂在当前父目标下（如场景下的弹窗定位试错）
python scripts/driver.py goal --session "{SESSION}" --title "试错：弹窗元素定位" --expected "定位成功" --parent-gid 2
```

- 新目标登记后自动成为**当前生效目标**，后续 `dump`/`act`/`js`/`api` 步骤自动归属其下；
- `verify` 完结该目标后自动切回其父目标。

#### 铁律：区分「自动化执行失败」与「业务 Bug」（必须遵守）

**严禁把测试工具自身的操作摩擦误判为业务 Bug。** 判定 `verify --fail` 必须具备**业务层面的证伪依据**，例如：

- 页面明确出现 500 / 403 / 4xx / 5xx 错误提示；
- Toast / 弹窗显示"提交失败""保存失败"等业务报错；
- 接口返回非 2xx 或业务错误码（`api` 命令可捕获）；
- 页面数据与预期明确不符（如列表为空但应有数据、状态字段错误）。

**以下情况严禁直接判为 Bug，必须走重试 / Wiki 查阅 / 报告为"脚本执行异常（Blocker）"：**

- 脚本找不到元素（TimeoutError / NoSuchElement）；
- 操作超时、执行异常；
- 元素未加载（可能是动态加载延迟、虚拟滚动、懒加载等操作摩擦）。

**⚠️ 但需综合考虑**：业务 Bug 也可能导致元素未加载（如接口报错导致列表渲染失败、前端崩溃导致按钮缺失）。因此不能机械地"找不到元素就判脚本异常"，也不能机械地"找不到元素就判 Bug"。正确做法：

1. 先**重试 / 重新 dump / 滚动触发加载**，排除操作摩擦；
2. 用 `api` 捕获接口，检查是否返回业务错误；
3. 用 `js` 提取页面实际状态（Toast、错误提示、数据）；
4. **有业务证伪依据** → `verify --fail` 判 Bug；
5. **无业务证伪依据、纯操作摩擦** → 走 Wiki 查阅 / 重试，或报告为"脚本执行异常（Blocker）"，不判 Bug。

### 5.3 执行中轻量化（不强制 wiki note）

**执行过程中 Agent 不需要详细构思解法并调用 wiki note**，避免打断执行流、增加交互轮次。

- `driver.py` 会在 `steps.jsonl` 中**自动忠实记录**"操作失败 → 重试 → 最终成功"的操作序列（含 URL、接口、试错次数）。
- 若 Agent 意识到某个关键 Trick，可**轻量标记**（可选）：

```bash
python scripts/driver.py wiki --wiki-cmd note --session "{SESSION}" --title "{问题}" --symptom "{现象}" --solution "{解法}" --project "{项目代号}" --retry-count 3
```

- `note` 暂存时即用沉淀判定标准过滤，不符合的直接提示不沉淀。
- 暂存到 `{session}.wiki_draft.json`（scratchpad）。

 - test `dump` 默认的轻量编号/console 输出保持兼容；`dump --deep` 才输出 ARIA 状态、可见几何与有限遮挡诊断。`act --deep` 对当前 `[data-agent-id]` 做只读遮挡提示，不自动关闭浮层或改变点击策略；报告疑似遮挡时动作仍继续。
- Toast 观察使用共享 ARIA/live-region collector 与弱几何 fallback；test 仍保留 Vue `$message` hook，proto 继续把 toast 作为 tap evidence；类名不是发现门槛。
- JS CLI 输入 `--code` / `--code-file` / `--code-stdin` / `--code-base64` 四选一，最多 1 MiB UTF-8；`--code-kind legacy` 默认兼容，明确模式为 expression/body/function。

### 5.4 禁止在测试中修复 Bug（强制）

- **测试过程中发现 Bug，严禁直接修改被测系统源码/配置来修复**（即使环境中存在源码）。
- 正确做法：用 `verify --fail` 记录 Bug，继续完成剩余测试流程，最终在报告中汇总 Bug 列表。
- 修复动作应交给开发人员，测试人员只负责**发现、记录、复现**。

### 5.5 白名单强约束（强制，隐私隔离铁律）

**所有操作必须走 `driver.py` 命令，严禁编写独立 Python 脚本绕过白名单机制。**

- **严禁**直接连接 CDP / 遍历 `ctx.pages` / 用独立脚本访问非白名单页面。
- **严禁**在独立脚本中读取非白名单页面的 URL、标题、内容。
- 所有 `dump` / `act` / `js` / `api` / `check_style` 操作必须通过 `driver.py` 命令执行，由白名单机制自动过滤。

**遇到非白名单页面（如点击后跳转到目标域名外的页面）：**

1. **先确认该页面是否为测试目标**。
2. 若是测试目标，**必须先在对话中向用户问询并获得明确授权**，再用 `add-prefix` 将其域名加入会话白名单：

```bash
python scripts/driver.py add-prefix --session "{SESSION}" --prefixes "https://目标域名"
```

3. **授权流程（必须完整执行，不可省略）**：LLM 先向用户展示目标域名并问询 → 用户明确同意（口头授权）→ LLM 才能调用 `add-prefix`。命令本身不再阻塞等待终端输入。
4. **LLM 严禁未经用户授权自行调用 `add-prefix` 绕过白名单**——授权责任在问询环节，未获用户同意就调用属于违反隐私隔离铁律。
5. 加入白名单后，才能通过 `driver.py` 命令访问该页面。
6. 若该页面不是测试目标，**禁止访问**，直接忽略。

**技术强约束**：`driver.py` 在每次操作前会检测当前页面是否在白名单内，不在则明确报错并提示 `add-prefix`，禁止静默访问。`add-prefix` 本身不阻塞输入，但**必须以用户明确授权为前提**（LLM 问询环节保证）。该检测基于会话 meta 区分，不影响其他任务的并发操作。

---

## 阶段 6：事后复盘（Post-Mortem）

> 目的：评估试错，统一沉淀经验。**在生成报告前完成。**

```bash
# 1. 复盘编译：统计试错次数，输出沉淀建议
python scripts/driver.py wiki --wiki-cmd postmortem --session "{SESSION}" --project "{项目代号}"

# 2. 汇总 scratchpad 待审草稿；此命令只列待办，不写 Wiki 卡片或清空草稿
python scripts/driver.py wiki --wiki-cmd commit --session "{SESSION}" --project "{项目代号}"

# 3. 需要持久化时，对每条候选完成双域 review、按需读取精确卡片正文并保存 new/update 决策；随后用带完整审阅数据的 write 命令
```

- `commit` 只汇总符合条件的草稿并提示逐条审阅；**不会写 Wiki 卡片，也不会清空草稿**。
- `postmortem --auto-write` 只输出候选建议，不持久化。所有卡片写入均须逐条完成 review →（候选合理时）review-body → review-decision → gated write；成功写入后才重建索引。

### 沉淀判定标准（什么值得沉淀）

一条候选经验**必须同时满足全部条件**才值得沉淀：

| 条件 | 说明 |
| --- | --- |
| 1. 试错次数 > 阈值(2) | 确实踩坑了，不是一次成功 |
| 2. 非业务 Bug | 是操作摩擦/技术机制问题，而非被测系统缺陷（业务 Bug 走 goal/verify --fail） |
| 3. 有明确解法 | 找到了可复现的有效操作路径 |
| 4. 可复用 | 同类场景/同技术栈下可再次应用 |

### 失效淘汰机制（Self-Healing）

前端更新迭代极快，旧经验可能在前端重构后失效。**当按 Wiki 经验操作仍报错时，标记该经验失效/降权**，防止盲目迷信旧 Wiki：

```bash
python scripts/driver.py wiki --wiki-cmd deprecate --session "{SESSION}" --file "tech_fingerprints/ui_element_plus/日期选择器fill不生效.md" --reason "当前版本选择器已变更"
```

- `deprecate` 降低卡片 confidence（0.9 -> 0.3），并追加 `⚠️ 已失效` 标记。
- 后续通过审阅门禁的 `write` 更新经验时，可在精确目标卡片上追加经验证的新解法。

---

## 阶段 7：生成报告（必须询问用户）

**每次测试结束、`close`/`cleanup` 之前，必须主动询问用户是否生成报告及输出目录。**

```bash
python scripts/driver.py report --session "{SESSION}" --out "{指定目录}" --attach "{附件源文件/目录1}" ["{附件源文件/目录2}" ...]
```

- `--out` 缺省为当前工作目录。
- `--attach` 可选，传入测试附件源文件或目录（可多个），生成时复制到 `report/attach/`，并在报告『测试附件』章节列出下载链接。
- 生成目录结构：`<指定目录>/report/{res, attach, html}`，html 用相对路径 `../res/xxx.png`、`../attach/xxx` 引用公共资源，便于整体迁移。
- 报告包含（仿 VirusTotal Behavior 标签页风格）：
  - **左侧 Sticky 导航栏**：带各板块计数 Badge 与 Scrollspy 可视监听联动；
  - **顶部 Topbar + 会话总览（Overview）**：核心指标五宫格卡片（浏览器引擎、白名单范围、步骤总数、网络请求总数、目标通过率）；
  - **测试目标与结果（Goals & Results）**：测试目标预期与实际结果比对；
  - **目标层级树形链路图（Execution Tree）**：第一层=顶层测试目标，操作/试错/临时子目标按层次挂在对应目标下，支持折叠与点击跳转；
  - **步骤明细审计流水（Audit Timeline）**：【完整线性流水保留作为审计基础】，支持操作类型快速过滤（点击/输入/提取/校验/JS/初始化等）与实时模糊搜索；
  - **网络通讯（Network Communications）**：集中汇总所有捕获的 HTTP 接口，点击行弹出完整详情（curl/请求头/Query/Body/响应头/响应体）；
  - **Bug 跟踪、本次沉淀经验、测试附件**等独立折叠卡片；
  - **机器友好数据契约**：内嵌 `<script type="application/json" id="__REPORT_DATA__">`，支持外部机器/CI 无损提取。
- 报告为**交付物，不纳入 cleanup 清理范围**。

---

## 阶段 8：测试后清理（磁盘回收必读）

| 命令 | 设计用途 | 重要边界 |
| --- | --- | --- |
| `close --session X` | 请求关闭本 session 启动的浏览器，并清理会话元数据 | 命令成功不必然证明所有后代进程均已退出；需核验 session 进程状态 |
| `cleanup --session X` | 清理指定 session 的残留元数据、profile、步骤/截图/目标/经验记录 | 仅限指定 session；若进程回收结果不明，session 必须保持隔离，不得复用 CDP |
| `cleanup`（不带 --session） | 面向所有会话残留的宽范围清理 | **慎用**：可能影响临时目录下其他未关闭会话；除非用户明确要求清理全部，否则使用 session 级清理 |

- 临时目录由运行环境决定；Windows 当前常见位置为 `%TEMP%\agent_web_e2e_sessions\`，profile 目录按 `profile_{session}` 命名。其他平台位置与进程回收能力须以实际环境检查为准。
- **每次测试结束的常规收尾：先 `close`，再 `cleanup --session`，之后用 `procs --session X` 复核。** 只有确认本 session 的驱动已退出且原 CDP 目标不再被旧进程占用，才可报告回收完成或重新使用；否则报告未确认并保持 session 熔断。
- 发生外层命令超时/中断时，立即遵守 `core-rules.md` 的“命令超时后的会话隔离”；不得自动重试或继续连接原 CDP。当前只有 Windows 路径经过本地检查；macOS/Linux 的进程树回收未验证，不能承诺清理保证。
- playwright Python 包与 pip 缓存属于 skill 运行环境，**不属于临时文件，不清理**。
- **报告目录 `<指定目录>/report/` 属于交付物，不纳入清理范围**，Agent 不得擅自删除。

---

## 阶段 9：动态决策范例（Few-shot 参照）

### 场景示范：

- **用户输入**：
    
    > "用我本地的便携浏览器 C:\browsers\chrome.exe，测试一下测试环境的业务系统 http://demo.example.com:8080/app，登录账号填 user1 密码 Pass@123，顺便登录中心是 http://demo.example.com:8080/auth"
    
- **Agent 的动态解析与执行步骤**（严格遵循端到端主流程）：
    
    1. **环境自检**：`python scripts/check_env.py` 确认 READY。
    2. **动态生成 Session**：`app_flow_3a9f`
    3. **解析浏览器**：`C:\browsers\chrome.exe`
    4. **解析受信任前缀**：`http://demo.example.com:8080/app` 与 `http://demo.example.com:8080/auth`
    5. **启动实例**：
        ```bash
        python scripts/driver.py init --session "app_flow_3a9f" --browser-path "C:\browsers\chrome.exe" --prefixes "http://demo.example.com:8080/app" "http://demo.example.com:8080/auth"
        ```
    6. **Wiki 定位**：`wiki probe --project "demo-app"`（标记经验索引，不注入全文）
    7. **目标登记**：`goal --title "登录" --expected "..."` 等（临时试错目标用 `--parent-gid` 挂到父目标下）
    8. **执行链路**：
        ```bash
        python scripts/driver.py nav --session "app_flow_3a9f" --nav "登录 > 首页"
        python scripts/driver.py dump --session "app_flow_3a9f"
        python scripts/driver.py act --session "app_flow_3a9f" --action fill --id 0 --text "user1" --purpose "填写账号"
        python scripts/driver.py act --session "app_flow_3a9f" --action fill --id 1 --text "******" --purpose "填写密码"
        python scripts/driver.py act --session "app_flow_3a9f" --action click --id 2 --purpose "提交登录表单"
        python scripts/driver.py check_style --session "app_flow_3a9f"
        python scripts/driver.py verify --session "app_flow_3a9f" --gid 1 --pass --actual "登录成功"
        ```
    9. **复盘**：`wiki postmortem` + `wiki commit`
    10. **报告**：询问用户后 `report --out "{指定目录}"`
    11. **清理**：`close` → `cleanup --session`

