# 命令参考（Command Reference）

> 本文件是 `web-e2e-tester` 技能的**测试模式命令参考**。主 SKILL.md 只保留模式分叉与共享铁律；原型模式命令见 `references/proto-mode.md` 与 `references/proto-spec.md`。

---

## 一、会话与操作命令

| 命令 | 作用 |
| --- | --- |
| `init` | 启动并绑定测试实例（动态 session/浏览器/前缀/起始页） |
| `dump` | 提取当前受信页面可交互元素并编号 |
| `act` | 执行点击/输入（`--action click/fill --id N [--text]`） |
| `js` | 在受信页面执行任意 JS |
| `api` | 捕获当前页面已触发的接口调用 |
| `upload` | 受控上传本地文件（--files/--selector/--filechooser） |
| `downloads` | 离线列出本会话已观测的下载及当前状态（不打开文件、不连接浏览器） |
| `check_style` | 盒模型视觉排版量化检查 |
| `tabs` | 查询可用受信句柄 |
| `add-prefix` | 动态将目标域名加入会话白名单（须先获用户授权） |
| `crop` | 局部微切片截图 |
| `goal` | 登记测试目标/预期（`--parent-gid` 可挂临时子目标） |
| `verify` | 校验目标（`--pass`/`--fail`） |
| `nav` | 设置当前页面导航面包屑（如 '菜单A > 菜单A1 > 页面C'） |
| `close` | 释放会话资源（杀进程+删 meta） |
| `cleanup` | 清理磁盘残留 |
| `report` | 生成 HTML 审计、机器可读 JSON/Markdown 和开发 LLM README |

### 1.1 交互操作

```bash
# 观察当前受信页面 (低 Token 纯文本，自动过滤外部无关Tab)
# dump 自动：稳定等待后截图 + 顶部标注条(步骤号/导航) + 元素存档为文本证据(📋)
python scripts/driver.py dump --session "{SESSION}"

# 执行点击（--purpose 记录本步目的，报告按目标层级展示；元素自动提取可读描述如「查询」）
python scripts/driver.py act --session "{SESSION}" --action click --id {ELEMENT_ID} --purpose "提交登录表单"

# 执行输入
python scripts/driver.py act --session "{SESSION}" --action fill --id {ELEMENT_ID} --text "{INPUT_CONTENT}" --purpose "填写账号"

# 盒模型视觉排版量化检查
python scripts/driver.py check_style --session "{SESSION}"

# 查询可用受信句柄 (仅在涉及多业务Tab切换时调用)
python scripts/driver.py tabs --session "{SESSION}"

# 将 tab_N 设为后续命令的默认焦点（免每条带 --tab；列表会标注 [默认焦点]/[最新]）
python scripts/driver.py tabs --session "{SESSION}" --switch tab_0

# 在受信白名单页面内执行 JS。短表达式可用 --code；多行内容建议用 file/stdin，避免 shell 展开与引用差异
python scripts/driver.py js --session "{SESSION}" --code-file "{LOCAL_JS_FILE}" --code-kind body --purpose "提取表格数据"
# 也可用 stdin（Bash 示例；PowerShell 可用 Get-Content -Raw | python scripts/driver.py js ... --code-stdin）
python scripts/driver.py js --session "{SESSION}" --code-stdin --code-kind body --purpose "页面诊断" <<'JS'
return {title: document.title, role: document.querySelector('[role=main]')?.getAttribute('role')};
JS
# --code 仍兼容原有 inline 输入；大小上限 1 MiB。--code-file/--code-stdin/--code-base64 与其互斥
python scripts/driver.py js --session "{SESSION}" --code "document.title" --code-kind expression --purpose "读取标题"

# test dump 深度模式（ARIA 与几何遮挡诊断，不改变默认输出）
python scripts/driver.py dump --session "{SESSION}" --deep
# act 遮挡诊断只给提示；即使报告疑似遮挡，原动作仍继续，不自动关闭或重试
python scripts/driver.py act --session "{SESSION}" --action click --id {ELEMENT_ID} --deep --purpose "核验目标控件"

# 捕获当前页面已触发的接口调用（方法/URL/入参/状态/响应体）
python scripts/driver.py api --session "{SESSION}" --note "登录接口"

# 回查历史已捕获接口（只读，不注入、不新建步骤）：定位「接口为什么报错」时用
python scripts/driver.py api --session "{SESSION}" --filter getNextNodeUser --last 10

# 设置当前页面导航面包屑（单独一列，后续步骤自动携带，直到下次变更）
python scripts/driver.py nav --session "{SESSION}" --nav "菜单A > 子菜单A1 > 详情页"   # 仅记录审计面包屑元数据，不执行 URL 导航；跨页请 tap 链接或通过 js 修改 location.hash
```

**截图取证自动化（防白板/防看不懂/防白等）**：`dump`/`act`/`js`/`verify` 按**分档等待**自动截图取证：
1. **等待分档（WAIT_NONE / WAIT_LOCAL / WAIT_NAV）**——不再“任何截图都等 4s”：
   - `WAIT_NAV`（导航/新开 tab）：等 `readyState=complete` + 网络资源 500ms 无新增 + 业务子 iframe 就绪（上限 2.5s）；
   - `WAIT_LOCAL`（**默认**，本地交互：输入/下拉/勾选）：**不做资源轮询、不等子 iframe**，仅单次 `evaluate` 等 UI 动画收尾（有界 400ms）；页面未就绪时自动升级为导航级等待；
   - `WAIT_NONE`：立即截图（Toast 等时效取证）。
2. **截图提速根因**：非激活标签页不产出新帧，Playwright 截图会等帧阻塞（1.7~5s 甚至超时）；**截图前必须 `bring_to_front()`**（实测降至 0.12~0.19s）。
3. **截图去重（需求 1.4）**：`dump` 前比对页面指纹（URL+可见元素(含 value)+正文前缀），相同则**跳过截图**并记 `shot_skipped=True`。
4. **接口超阈值即取证（需求 1.2）**：业务请求在飞超过阈值（click 1000ms/本地 700ms）未完成 → 判 `pending`、立即结束等待、记 `pending_api`；心跳/长连接不计入。
5. **Toast 即时取证（需求 2.2）**：操作后立即探测可见提示，命中即 `WAIT_NONE` 截图并记 `toast`/`toast_shot`（等稳定等待后再截只会截到空页）。探测为**双通道**：操作后 0.2s 短窗首探 + 接口静默等待每轮 tick 复用（`on_toast`，仅触发一次）。
6. **单步耗时构成（本地交互实测 ~2.6s）**：CDP 连接与进程启动 ~1.2s（每条命令固定开销）+ 操作与接口静默 ~0.7s + 截图 ~0.6s。整页 HTML 兜底（`fill_document_bodies`）**仅在确有 document/当前 URL 请求缺响应体时才调** `page.content()`（重页可达 0.9s/次）。
2. **元素高亮**：`act` 操作前自动滚动元素到视口中心 + 红色描边，截图肉眼可见点了哪里；
3. **顶部标注条**：截图顶部自动叠加 `#步骤号 | 导航: xxx > yyy | 目的: xxx`，审计时一眼定位；
4. **元素存档**：`dump` 的元素同步存档为 `dump_NNNN.txt` 文本证据（截图看不见的 DOM 信息可审计、可搜索），报告证据列同时展示 📷截图 + 📋元素 + 🔔提示取证。

**步骤目的（--purpose）**：`dump`/`act`/`js`/`check_style`/`api` 支持 `--purpose "本步目的"`，报告按目标层级展示目的；缺省时自动归属当前生效目标（`goal` 登记后自动切换，`verify` 完结后自动切回父目标）。

**截图就绪审计**：首次截图、URL 变化、新标签页或本地探测未就绪时升级为导航档，等待可见内容和业务 iframe。预算耗尽仍保留受信页的超时现场，但 `shot_readiness.status` 不会标为 `ready`；不要仅凭 PNG 判断业务已完成。`--evidence` 在等待后定位并有界重试。源页关闭时只观察受信新页，不重放操作。

### 1.2.1 证据定位（--evidence，防“截了但看不到”）

截图只截**当前视口**，目标证据可能在列表末页/视口外。传 `--evidence` 时先定位 → 滚动到视口中心 → 红框+浅黄底高亮 → 校验可见性，再截图：

```bash
# 四种定位表达式：css:<选择器> / text:<文本> / <data-agent-id> / 裸文本
python scripts/driver.py js --session "{SESSION}" --evidence "text:张三涉嫌处罚事项测试-1案" --code "..." --purpose "取证：新立案记录在列表可见"
python scripts/driver.py dump --session "{SESSION}" --evidence "css:.el-table__body-wrapper tbody tr" --purpose "取证：列表区域"
python scripts/driver.py act --session "{SESSION}" --action click --id 8 --evidence "text:查询结果" --purpose "点击查询并取证结果"
python scripts/driver.py verify --session "{SESSION}" --gid 3 --pass --actual "..." --evidence "text:立案审批"
```

- 定位结果记入步骤 `evidence` 字段（`found`/`how`/`inViewport`/`top`/`bottom`/`text`），**定位失败不阻断主流程**，仅回报 `found=false` 供审计；
- **传 `--evidence` 时强制截图**（高亮是视觉变化、不进指纹，若仍走去重会“定位了却不截图”）；
- **列表类证据**：先用查询条件缩小范围 + 翻页定位到记录所在页，再 `--evidence` 定位该行（不要只截当前页）；
- 高亮仅用于本次取证，截完即清除，不污染被测页面；
- **截图仅作人类审计证据**：Agent 判断一律走 DOM 文本探针，不引入“让模型读图识别”的机制（防 Token 膨胀）。

### 1.2.2 截图去重（全命令统一）

所有截图命令统一走 `capture_shot_dedup`，截图前计算页面指纹（URL + 可见元素（含表单 `value`）+ 正文前缀）：

| 命令 | 去重 | 说明 |
| --- | --- | --- |
| `dump` / `js` / `check_style` | ✅ 启用 | 只读命令：同页无变化 → 跳过截图并记 `shot_skipped=True`（元素清单/接口采集仍保留） |
| `act` / `verify` | ❌ 不去重 | 动作/结论证据：每步都要独立截图 |

- 指纹状态**跨命令共享**（`last_shot_fp` 存于会话 state）：任何命令实际截图后都会更新指纹，避免后续只读命令拿旧指纹误判“有变化”。
- 同一页面无操作、无输入、可观察元素无变化时**不再反复截图**（诊断类 `js` 命令尤甚）。

### 1.3 测试目标层级（goal --parent-gid）

明确的顶层测试目标是报告树的第一层；测试中的临时试错目标/新增子目标用 `--parent-gid` 挂到对应父目标下，形成层级：

```bash
# 顶层目标（报告树第一层，同级目标互为兄弟）
python scripts/driver.py goal --session "{SESSION}" --title "登录系统" --expected "进入首页"

# 临时子目标/试错目标：挂在当前父目标下（如场景一下的弹窗定位试错）
python scripts/driver.py goal --session "{SESSION}" --title "试错：弹窗元素定位" --expected "定位成功" --parent-gid 2
```

- 新目标登记后自动成为**当前生效目标**，后续 `dump`/`act`/`js`/`api` 步骤自动归属其下（无需每次 `--under-gid`）；
- `verify` 完结该目标后自动切回其父目标；
- 也可显式指定归属：`--under-gid N`（`dump`/`act`/`js`/`check_style`/`api` 通用）。

### 1.4 页面导航面包屑（nav 命令）

页面导航是报告的**单独一列**（不是分支）。两种方式维护：

```bash
# 方式一：显式设置（推荐，进入新页面时调用一次）
python scripts/driver.py nav --session "{SESSION}" --nav "菜单A > 子菜单A1 > 详情页"

# 方式二：dump 自动探测（el-breadcrumb / ant-breadcrumb / .breadcrumb），探测不到则保留人工设置
```

后续所有步骤的导航列自动携带，直到下次变更。

### 1.5 动态白名单扩展（add-prefix，需用户对话授权）

遇到非白名单页面（如点击后跳转到目标域名外的页面）时，若该页面是测试目标，**必须先在对话中向用户问询并获得明确授权**，再将其域名加入会话白名单：

```bash
python scripts/driver.py add-prefix --session "{SESSION}" --prefixes "https://目标域名"
```

- **`add-prefix` 不再阻塞等待终端输入**（LLM 无法在工具调用中应答 stdin）：授权责任前移到 LLM 问询环节——**LLM 必须先在对话中向用户展示目标域名并问询，获得用户明确同意后**才能调用本命令。
- **LLM 严禁未经用户授权自行调用 `add-prefix` 绕过白名单**——未获用户同意就调用属于违反隐私隔离铁律。
- 更新会话 meta 的 prefixes，基于 session 区分，不影响其他任务。
- 加入白名单后，才能通过 `driver.py` 命令访问该页面。

### 1.6 上传文件（upload 命令，原生集成受控通道）

所有上传操作统一走 `driver.py upload`，受会话白名单严格保护，并自动向 `steps.jsonl` 记录审计留痕。

```bash
# 1. 基础上传：通过文件选择器上传 1 个文件
python scripts/driver.py upload --session "{SESSION}" --files "temp/doc1.pdf" --selector "input[type=file]" --purpose "上传附件"

# 2. 批量上传多个文件（按顺序填充匹配的 input 框）
python scripts/driver.py upload --session "{SESSION}" --files "temp/doc1.pdf" "temp/doc2.pdf" --selector ".file-uploader input"

# 3. 指定上传第 n 个输入框（--nth 0 为第一个）
python scripts/driver.py upload --session "{SESSION}" --files "temp/doc.pdf" --selector "input[type=file]" --nth 0

# 4. 拦截原生文件选择器（filechooser，兼容动态创建 input 或按钮唤起文件窗口）
python scripts/driver.py upload --session "{SESSION}" --files "temp/doc.pdf" --filechooser --purpose "点击上传按钮拦截系统文件选择器"
```

### 1.6.1 浏览器下载（测试模式）

```bash
python scripts/driver.py downloads --session "{SESSION}"
```

`act` / `js` 在操作前监听 Chromium 下载事件。下载证据要求发起页、发起 frame 及其祖先受信，远程下载目标也须命中白名单；受信 frame 内生成的 Blob/Data 不记录载荷 URL。离线查询和报告归档会再次校验记录的来源与目标。`out_of_scope` 不包含被拒绝的地址或文件名，也不会复制文件；旧记录若缺少可核对的来源信息，同样不归档。仅将校验通过且已完成的文件复制到 `report/downloads/`，不打开或执行。

仅覆盖命令观察窗口，不保证采集未知 frame、未知新标签页或页面越界后的下载。Chromium 的写入策略作用于测试上下文，命令退出时尝试恢复默认；这是**证据过滤**，不是网络拦截，浏览器可能已发出请求或写入临时 profile，策略恢复失败时应停止复用该会话并按规约清理。`pending` 尚未确认完成，`canceled` 为已观察到取消，`unavailable` 表示文件或探测不可用。原型模式不启用该证据通道。

### 1.6.2 本地浏览器回归

浏览器夹具不会自动选择、下载或切换浏览器。显式设置 `WEB_E2E_BROWSER_PATH` 后再运行 `python -m unittest discover -s tests`；值与 `--browser-path` 一致：`edge`、`chrome` 或用户指定且兼容 Playwright CDP 的绝对可执行文件路径。未设置时仅运行不依赖浏览器的测试。

### 1.7 校验目标

```bash
# 目标通过
python scripts/driver.py verify --session "{SESSION}" --gid 1 --pass --actual "成功进入首页"

# 目标失败（不符合预期）→ 记为 Bug
python scripts/driver.py verify --session "{SESSION}" --gid 2 --fail --actual "点击登录后报错 500"
```

---

## 二、Wiki 命令族

| 命令 | 作用 |
| --- | --- |
| `fingerprint` | 识别页面技术栈指纹 |
| `wiki probe` | 执行前轻量定位（识别技术栈 + 标记经验索引，不注入全文） |
| `wiki lookup` | 按需检索经验；带 `--keyword` 时可能返回匹配卡片正文，适合解题检索，不代替跨技术/业务域的 review，也不能单独证明候选正文已审阅 |
| `wiki note` | 暂存候选经验到 scratchpad，不持久化 Wiki 卡片 |
| `wiki commit` | 汇总符合条件的草稿并输出逐条审阅提示；不写入 Wiki、不清空草稿 |
| `wiki deprecate` | 标记经验失效/降权（confidence→0.3、置 `deprecated: true`、刷新 `updated`），并自动重建索引 |
| `wiki write` | 通过当前 session 审阅门禁后新建卡片或更新审阅过的精确索引路径；写入后自动重建索引 |
| `wiki postmortem` | 统计重复步骤并输出沉淀候选；`--auto-write` 也只输出建议，不持久化写卡 |
| `wiki index` | 全量重建结构化索引 `index.json` 与人类可读 `index.md`；持久化卡片变更成功后自动触发 |
| `wiki search` | 全文检索经验 |
| `wiki stats` | 统计 wiki 规模 |

```bash
# 测试启动：探针后按任务目标、观察问题和预期结果跨技术/业务索引比较摘要
python scripts/driver.py wiki --wiki-cmd review --session "{SESSION}" --project "{PROJECT}" --wiki-terms "{TARGET}" "{OBSERVED_OBSTACLE}" "{EXPECTED_RESULT}"
# 只有合理候选需要核验时，按返回的精确 rel 路径逐张读取正文；这才记录为 body_reviewed
python scripts/driver.py wiki --wiki-cmd review-body --session "{SESSION}" --file "{INDEXED_REL_PATH}"
# 明确选择 new 或 update 并保存本 session 审阅记录
python scripts/driver.py wiki --wiki-cmd review-decision --session "{SESSION}" --wiki-review-searches "{DOMAINS_AND_QUERIES_JSON}" --wiki-candidates-json "{CANDIDATES_JSON}" --outcome update --classification technical --rationale "{WHY_SAME_PROBLEM}" --review-evidence "{OBSERVED_REUSABLE_EVIDENCE}" --update-target "{EXACT_REL_PATH}"
# 持久化时必须传回与收据完全一致的审阅数据；update 目标必须是审阅过的精确路径
python scripts/driver.py wiki --wiki-cmd write --session "{SESSION}" --title "{CARD_TITLE}" --symptom "{SYMPTOM}" --solution "{SOLUTION}" --tech-key "{TECH_KEY}" --outcome update --classification technical --wiki-review-searches "{DOMAINS_AND_QUERIES_JSON}" --wiki-candidates-json "{CANDIDATES_JSON}" --rationale "{WHY_SAME_PROBLEM}" --review-evidence "{OBSERVED_REUSABLE_EVIDENCE}" --update-target "{EXACT_REL_PATH}"
```

候选比较读取当前 `index.json` 摘要，不扫描或读取其他卡片正文。候选正文只通过 `review-body` 精确路径按需读取。session 审阅记录绑定该索引的稳定指纹；索引变动后必须重新 review。

### 2.2 用法

```bash
# 识别技术栈指纹
python scripts/driver.py fingerprint --session "{SESSION}"

# 执行前轻量定位（标记经验索引，不注入全文）
python scripts/driver.py wiki --wiki-cmd probe --session "{SESSION}" --project "{项目代号}"

# lookup 是检索入口；候选复用判断仍须使用上方 review / review-body 流程
python scripts/driver.py wiki --wiki-cmd lookup --session "{SESSION}" --project "{项目代号}" --keyword "{关键词}"

# 暂存候选经验（draft only）
python scripts/driver.py wiki --wiki-cmd note --session "{SESSION}" --title "{问题}" --symptom "{现象}" --solution "{解法}" --project "{项目代号}" --retry-count 3

# 汇总待审草稿；此命令不会写卡或清空 scratchpad
python scripts/driver.py wiki --wiki-cmd commit --session "{SESSION}" --project "{项目代号}"

# 标记经验失效/降权（遵循某条 Wiki 经验执行仍报错时）
python scripts/driver.py wiki --wiki-cmd deprecate --session "{SESSION}" --file "tech_fingerprints/ui_element_plus/日期选择器fill不生效.md" --reason "当前版本选择器已变更"

# 持久化写入示例（必须先完成 review → review-body（如有候选）→ review-decision）
python scripts/driver.py wiki --wiki-cmd write --session "{SESSION}" --title "{问题}" --symptom "{现象}" --solution "{解法}" --project "{项目代号}" --outcome new --classification business --wiki-review-searches "{DOMAINS_AND_QUERIES_JSON}" --wiki-candidates-json "{REVIEWED_CANDIDATES_JSON}" --rationale "{WHY_NO_EXISTING_CARD_FITS}" --review-evidence "{OBSERVED_REUSABLE_EVIDENCE}"

# 复盘编译；即使带 --auto-write 也只输出候选，不写入 Wiki
python scripts/driver.py wiki --wiki-cmd postmortem --session "{SESSION}" --project "{项目代号}" [--auto-write]

# 生成全局索引
python scripts/driver.py wiki --wiki-cmd index

# 全文检索
python scripts/driver.py wiki --wiki-cmd search --keyword "{关键词}"

# 规模统计
python scripts/driver.py wiki --wiki-cmd stats
```

---

## 三、通用参数

- JS 输入通道按 shell-neutral 方式使用：`--code` / `--code-file` / `--code-stdin` / `--code-base64` 四选一，最大 1 MiB UTF-8；`--code-kind legacy` 默认兼容，显式 `expression/body/function` 使用稳定包装。所有通道仍经原 session 白名单守卫与步骤审计。
- `--code` / `--code-file` / `--code-stdin` / `--code-base64`：`js` 的互斥代码来源；文件/stdin/base64 必须为 UTF-8，统一最大 1 MiB。
- `--code-kind legacy|expression|body|function`：指定求值包装。默认 `legacy` 保留既有启发式；expression 原样求值，body 作为 async function body，function 调用传入函数。
- `--deep`：test `dump` 输出额外 ARIA/几何观察；test `act` 输出非阻断遮挡提示。不会自动关闭遮挡层或改变 proto ref。
- `--json-errors`：错误时输出 JSON envelope 并返回非零；成功 stdout 保持原样。
- `--branch`：分支路径（如 `main/approval`），决定树形链路结构
- `--shot`：操作后捕获当前页面截图作为证据
- `--evidence`：证据定位表达式（`css:<选择器>` / `text:<文本>` / `<data-agent-id>` / 裸文本）；截图前先滚动到可见并高亮，解决证据在视口外截不到的问题（传此参数时强制截图）
- `--last`/`--filter`：api 回查模式——`api --last 20 --filter 关键词` 直接检索历史步骤中已捕获的接口（method/url/params/response/purpose），只读不注入、不新建步骤
- `--switch tab_N`：tabs 命令将 tab_N 设为后续命令的默认焦点（写入 last_target_url，免每条带 --tab）
- `--hook-messages`：init 时开启前端响应捕获——操作前自动挂钩 UI 库消息方法（Element UI $message 等），闪现过快的校验提示也会记入步骤（msgs 字段）并随命令回显「前端响应: …」
- `--purpose`：本步骤目的说明（报告按目标层级展示）
- `--project`：项目代号（Wiki 用）
- `--out`：报告输出根目录
