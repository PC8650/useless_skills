# 原型模式流程（Prototype Mode）

> 本文件是 web-e2e-tester 技能**原型模式**的完整流程与铁律（自 SKILL.md 差分迁出）。
> 七层快照 schema、tap 状态卡片、proto/ 产物格式细节见 `references/proto-spec.md`；模式分叉判断与共享铁律见 SKILL.md。

## 原型模式（Prototype Mode）

> 完整规范（七层快照 schema、tap 状态卡片、proto/ 产物格式、截图三分类禁令、全遍历策略）见 **`references/proto-spec.md`**。

### 定位

针对在线/本地 HTML 类型原型的**可观察元素扫描 + 有证据的交互分支探索**，产出 `proto/` 结构化产物，供开发 LLM 不读图、不试错地理解页面布局与逻辑。所谓“完整”仅指已声明观察边界内的已发现候选均已处理；不得把有限扫描预算、启发式候选或单次快照声称为任意 Web 实现的绝对穷尽。

> **产物定位 = 样式参考，非实现蓝图（强制声明）**：原型与目标项目可能使用不同组件库，相同视觉有不同实现路径；
> 开发 LLM 应从产物提取**视觉规格（token 级）与交互逻辑（状态机）**，按**目标项目自身组件库与编码规范**实现，
> 而非照搬原型组件类名（`.el-*`/`.vxe-*` 仅为溯源参考）。此声明必须写入 `proto/README.md` 首屏与各 html 页脚。

### 采集架构总图（四层叠层，不设技术锚点）

> 采集能力按「覆盖面由宽到窄、精确度由低到高」分四层；上层向下兼容，不硬锁任何技术实现。

```
第一层：通用默认采集（标准 DOM / ARIA / CSS 平台证据）
──────────────────────────────────────────────────────────────────────
scan 的布局/文本/表单/表格/浮层/交互快照；refs 基于 route/结构地址/稳定语义属性的哈希，重渲染尽量复用；未知紧凑控件簇不按标签文案分类
+ 交互候选证据：原生语义、ARIA、tabindex、contenteditable、可见行为提示
+ 表格：native table / ARIA grid；computed-style 的 sticky/fixed 仅为候选
+ 实际溢出范围、前后状态签名与动作后新增交互 refs
覆盖：标准 DOM 可观测事实及有限预算内的候选，为 LLM 主动探索提供初始证据
机械盲区（不是探索停止点）：addEventListener 监听器不能由标准 DOM 内省；非语义元素与闭合 shadow、frame、canvas、服务端状态需结合授权、可见线索及状态差分判断，无法验证时才记录具体 unknown 边界
   ▼
第二层：技术镜面采集（组件库类名层，仅作提示不作判定依赖）
──────────────────────────────────────────────────────────────────────
已知库类名提示（el-*/vxe-*/ant-*）——用于「推测」而非「判定」
例：is-disabled/is--disabled 类名匹配、role 属性、aria-* 标注
用途：为已知实现补充快照字段；不得成为通用扫描入口或完整性证明
盲区：自定义组件、版本变动、非标实现
   ▼
第三层：LLM 主动探索与证据对比（判定层，技术路径无关）
──────────────────────────────────────────────────────────────────────
scan/tap 是初筛：提供可见 DOM/ARIA、候选、状态差分、预算与边界；不是页面规范，也不是完整性结论
LLM 对每个状态循环执行：读快照 → 提出行为假设 → 选安全且信息量高的验证动作 → 比较前后态/反例 → 保留变化并 scan 后继状态 → 检查新增 refs 与未解释线索。重扫对账只将同一 state 中当前完整快照确认消失的旧 ref 标为 superseded；不同状态任务独立保留，不完整 scan 不据此淘汰候选
监听器不可内省不代表不可探索：结合可见布局、交互迹象、动作影响和跨状态差分，主动提出候选；无安全证据时保持 unknown
停止依据：声明范围内候选/转移已处理、后继状态已展开、未解释线索已复查、coverage 无未决项；结论只对声明范围成立
   ▼
第四层：探针沉淀（可复用的观察手段，不沉淀有限语义词表）
──────────────────────────────────────────────────────────────────────
先用只读 `framework-hints` 收集技术实现线索，再由 LLM 选择通用探针；现场探查可复用时 probe-save → 后续 probe-run。沉淀通用观测/比较方法，不硬编码某种语言、标签或少数控件样例；框架提示不改变交互候选门槛或覆盖结论。
遗漏修补：通用事实缺失→修扫描器；实现特有证据→可选适配器；探索方法可复用→探针；均不能替代 LLM 对当前页面的状态化判断
```

**增长点**：从「改 skill 源码」变为「沉淀探针片段」；只有通用层遗漏才需要改采集器源码。

**与既有层的关系**：
- 第一层 = scan 的主产物（七层 schema）
- 第二层 = 类名提示，不作判定依据
- 第三层 = 探针片段库（已有 framework-hints / select-options-generic / table-frozen-scroll / container-scroll-scan 种子）
- 第四层 = LLM 确认清单（proto-spec 八.5）+ 探针沉淀

### 主流程

```
[发起原型理解任务]
   │
   ▼
① 环境自检      check_env.py（同测试模式阶段 0）
   │
   ▼
② 参数绑定+init  proto init（动态 session / 浏览器 / 前缀 / 起始页）
   │
   ▼
③ 排除口径登记   exclude（用户任务描述中的排除声明 → --source "起始口径"；中途打断追加 → --source "中途追加"）
   │
   ▼
④ 范围识别      原型起点先作入口观察；起点本身不自动纳入范围。scan 菜单/链接证据（文案、父子层级、href、标题/面包屑）→ LLM 按用户语义逐项登记 included/excluded/pending
   │              └─ pages --add-current --scope-status included 纳入；scope --page ... --scope-status excluded/pending 留痕；traverse 只走有显式 scope 决策证据的 included/jump_target；未知跨页目标只登记 pending 并返回来源页，禁止 tap/traverse 自动晋升 jump_target。LLM 按用户范围及标题/目录证据显式执行 scope 决策后才可探索；菜单/标签栏/面包屑等 chrome 链接不自动扩展范围；excluded 优先级更高
   ▼
⑤ 全量快照      scan --page "页面名"（七层 schema + 交互元素编号；懒加载/虚拟列表先 scroll 触发再 scan）
   │
   ▼
⑥ 结构初筛      traverse --session S --budget-seconds ... --max-rounds 1（默认只做 included/jump_target 页面的 scan 并输出 frontier；不自动 tap）
   │              └─ LLM 读取 frontier，按信息增益/风险选择一个 refs 或控件簇，使用 tap/js/probe 主动探索；每次动作后 scan 并刷新 frontier；可带 --diff 输出前次快照与当前快照的结构化变化
   │              └─ 分支现场由 LLM 控制：打开后先 scan；完成当前分支内部 refs 后显式 branch-close。原型确认框先记录提示与按钮，再点正向确认并 scan 结果态；取消/关闭按钮不是确认动作
   │              └─ traverse --auto-tap [--auto-branch] 对 read_only/reversible_candidate/selection_candidate/navigation_candidate/submit_candidate 与明确识别的 confirmation_candidate 运行；提交类按钮会被点击并记录前后态，确认框先取证后点正向按钮并保留结果分支。普通 unknown-effect 仍交给 LLM
   ▼
⑥.5 LLM 主动探索与范围内停止判定（强制）
   │              ├─ frontier --session S：读取候选账本，包含 base state、branch state、trigger/refs、控件簇/滚动/frame/shadow 任务与 pending scope
   │              ├─ LLM 逐项评估信息增益、风险和可恢复性；对下拉/级联/树/Tab/自定义组件主动选择不同选项、展开不同节点、输入不同值
   │              ├─ 用 tap --action click/fill/hover、js 原语或探针执行选定动作；禁止只等待脚本“自动穷尽”
   │              ├─ 每次动作后 scan/观察状态差分；再 frontier 刷新候选；同一页面不得机械重复无增益动作
   │              ├─ 从本地原型/需求/验收材料识别关键业务流程，用 flow register/add-step 建账；区分入口观察与业务结果分支，分别填写 expected 与实际 observed；verified 必须引用当前会话真实事件/状态 ID
   │              ├─ 重复打开同一弹窗只验证“弹窗打开”步骤，不等于验收/审核/查询后的业务结果已覆盖；缺结果或未授权提交时保留 blocked/unresolved
   │              ├─ 对机械候选之外可见且疑似可操作/可改变状态的元素主动探查；不得以“没被 scan 标记”为无交互证明
   │              ├─ 检查 coverage、frontier、预算截断、未解释差异和不可观察边界；不可观察项在授权范围内探查，否则具体记录 unknown/unreachable 原因
   │              ├─ 范围守卫：跨页导航先对照本轮声明范围；新目标仅登记 pending 并返回来源页，未显式 scope 前不 scan、不遍历、不加入产物清单
   │              └─ frontier 无安全/有增益候选，且 coverage 无未决项后，才可声明当前账本收敛；结论不扩展到账本之外
   │              补采循环：frontier → LLM 选择动作 → scan → frontier 刷新 → 直到收敛或明确报告未决缺口
   ▼
⑦ 产物生成      emit --out "{目录}" → {目录}/proto/（--out 为父目录，产物落在 <父目录>/proto/；以 proto 结尾时直接作产物根，缺省 ./proto/；index.html + pages/*.html 语义还原 + data/*.md 结构册
   │                + data/*.snapshot.json + data/state-machine.json + annotations/*.md + assets/ + README.md）
   ▼
⑧ 清理          close → cleanup --session（proto/ 产物属交付物，不纳入清理）
```

- **ARIA/ref 分离**：`interactive[]` 可带 `explicit_role` 与 `aria{}` 状态属性供判断；`aria-expanded/selected/checked` 等动态值只作快照字段，不进入 ref identity。新 session 的 identity v2 不含 `role`/任何 `aria-*`；无版本字段的 legacy session 继续按 v1 key 以避免 ref 漂移。`tap --ref` 的有限 `geometry_evidence` 是诊断附加字段，保留简短 blocker 结构属性，不含完整遮挡文案，也不改变 event identity/dedup。
- **Toast 观察**：scan/tap 共享 ARIA alert/status/live-region 观察器，并保留短生命周期 fixed 几何弱 fallback；proto `__protoToastLog` 仍为字符串数组、tap 状态卡的 `toasts[]` schema 不变。
- **遮挡策略**：proto 不因 overlay/遮挡诊断一刀切阻止 tap；可见 overlay 内 refs 仍是普通待探索任务。几何证据不自动关闭浮层或重试操作。

### 原型模式铁律

> **覆盖门禁 v2.2**：`resolve completed/unreachable` 必须提供 `--proof-json` 并通过账本验证；自由文本 reason 不能解除候选。跨 page/state 相同 ref 不得抵账。新路由默认 pending，禁止 traverse/tap 自动晋升 jump_target；需显式 scope 决策。`--auto-tap` 跳过普通 unknown-effect，但确认弹层先记录前态，再点击正向确认并 scan 结果态。`--force-incomplete` 必须提供 `--incomplete-reason` 并将其写入 README。
>
> **实现边界**：coverage 会重验 completed/unreachable 任务的结构化证据，并门禁已登记账本；但不能机械证明 LLM 已逐项阅读/复核 frontier。emit 前须实际运行 `frontier`，README 仅保留复核要求和未决缺口摘要；逐项任务与完整阻断原因详见 `data/coverage.json`。可见 overlay 内部控件按普通 ref 待办逐项探索；未展开的下拉/级联/搜索面板不在快照中，须主动展开再 scan。当前无独立 overlay-review 签认命令。

> 本模式的“全遍历”指在已声明、可观察且未截断的范围内处理所有已发现候选；对任意非语义 DOM/监听器闭包/closed shadow/cross-origin frame 等无法由浏览器标准接口穷尽的实现，不宣称绝对完整。条件出现的元素必须经动作后保留现场、后继 scan 入账。

1. **不截图**：CSS 可还原元素一律文本+样式 token 描述，**禁止截图引用**；仅 canvas/地图等非 DOM 渲染允许 crop 进 `assets/`；img/背景图记 URL 存档（存档≠截图）。
2. **不 wiki、不 report**：无 postmortem/commit/report 步骤；产物不依赖 steps.jsonl。
3. **边界内探索，不宣称绝对穷尽**：已发现的 `interactive[]` 候选进入探索队列，含批注未写明的元素；候选发现策略/预算截断须写入 coverage 并阻断完整 emit。`traverse` 默认只做结构初筛与安全分支取证，不自动穷举分支内部选项；LLM 必须通过 `frontier` 选择有信息增益的动作并主动验证。事件以 `branch_cleanup` 记录 scan/关闭结果；后继 scan 的新 ref 归属该新状态并形成独立待办。`action_class` 仅表达操作原语风险候选，不靠按钮文字猜副作用，也不代替授权。`action_taken` 由通用观察差分归纳为 navigation/overlay/panel/form/list/table/selection/scroll/structure/content/toast 等类别，并保留 evidence；不可内省监听器、closed shadow、跨域/未授权 frame、canvas 与服务端状态须标 unknown/unreachable，不得静默排除。DOM 恢复不代表服务器端副作用已回滚。
4. **排除口径对话驱动**：用户任务描述中的排除声明（如 `demo-mark` 红框、特定行）解析为规则经 `exclude` 登记（--source 起始口径）；中途打断追加（--source 中途追加）；scan/emit 全程生效，产物单列排除说明。**排除=整体摘除+自动补位**：被排除元素不保留占位，下方元素上移补位，因子元素排除而空壳的上游容器级联剪枝（非视觉隐藏，详见 proto-spec.md 排除机制）。
5. **产物精度定位**：语义 HTML + CSS 变量 token 还原追求“结构正确 + token 准确”，不做像素级；README 必须声明“初步推理脚手架”性质。
6. **白名单隐私铁律同测试模式**：所有操作走 `proto.py`（经 driver 分发），严禁独立脚本绕过白名单；非白名单页面先问询授权再 add-prefix。
7. **进程处置与超时隔离（强制，与测试模式共用）**：driver 命令超时、中断或结果不明时，立即冻结该 session 的 tap/scan/CDP 后续操作，不自动重试、不复用原调试端口；按 `references/core-rules.md` 用 `procs --session S` 核实，再用 session 级 `kill --session S --pid <PID>` 或 `close`/`cleanup --session S` 处理。清理后须复核该 session 进程及 CDP 目标归属；不能确认时保持熔断并报告。**严禁按镜像名全杀**（如 taskkill /IM python.exe）。脚本声明支持多个平台不等同于进程树回收已跨平台验证；当前仅有 Windows 环境可核验，macOS/Linux 的进程回收能力标为未验证，不承诺成功。
8. **状态覆盖门禁（强制）**：scan 为每个状态建立 ref 待办；tap 的前态/后态及转移分别记账，动作后条件出现的控件必须在后继 scan 中登记并覆盖。未扫描路由、新增 ref、滚动/未知控件簇/浮层/frame/shadow 待办、候选发现截断均阻断默认 emit。不可观察边界可按授权单独扫描或记录为 unresolved；`resolve unreachable` 必须提供 `--proof-json` 可核验证据，`--reason` 仅作说明；未知不等于完成。不同 page/state 的同 ref 不可互相抵账。`--force-incomplete` 必须提供 `--incomplete-reason`，README 记录接受原因及未决项；coverage/README 仍显示未决项，不得因接受草稿而把门禁标成通过。

### 命令速查（细节见 proto-spec.md 第二节）

```bash
python scripts/driver.py proto --proto-cmd init    --session S --browser-path "{RESOLVED_BROWSER_PATH}" --prefixes URL [--start-url URL]
python scripts/driver.py proto --proto-cmd exclude --session S --rule "css:.demo-mark" --source "起始口径"
python scripts/driver.py proto --proto-cmd pages   --session S --add-current "页面显示名" --scope-status included --scope-reason "用户语义与菜单上下文"   # --list 查看 | --remove 移除
python scripts/driver.py proto --proto-cmd scope   --session S --page "候选页" --scope-status excluded --scope-reason "不属于本轮语义范围"
python scripts/driver.py proto --proto-cmd scope   --session S --page "候选页" --scope-status included --scope-reason "用户语义与菜单上下文"
python scripts/driver.py proto --proto-cmd scope   --session S --page "候选页" --scope-status pending --scope-reason "语义证据不足，待判定"
python scripts/driver.py proto --proto-cmd scope   --session S --page "候选页" --scope-status pending --scope-reason "语义证据不足，待判定"
python scripts/driver.py proto --proto-cmd scan    --session S --page "页面名" [--diff]  # --diff 仅报告结构差异，不截图、不代替语义判断
python scripts/driver.py proto --proto-cmd traverse --session S --budget-seconds 300 --max-rounds 1   # 仅 scan + 输出 frontier
python scripts/driver.py proto --proto-cmd frontier --session S                                    # refs、动作后待 scan 状态、关键流程一览
python scripts/driver.py proto --proto-cmd flow --session S --flow-action register --flow-id acceptance --title "整改验收" --source "本地演示/验收材料"
python scripts/driver.py proto --proto-cmd flow --session S --flow-action add-step --flow-id acceptance --step-id view-materials --description "查看材料弹层并核对字段/预览下载入口" --page "整改验收" --ref N --expected "材料列表及操作入口可见" --branch-key dialog-open --step-source "dist 演示脚本 A5"
python scripts/driver.py proto --proto-cmd flow --session S --flow-action add-step --flow-id acceptance --step-id accepted-result --description "验收后的状态与通知变化" --page "整改验收" --expected "按本地演示分支判据核对" --branch-key accepted --step-source "dist 演示脚本 A8"
python scripts/driver.py proto --proto-cmd flow --session S --flow-action update --flow-id acceptance --step-id view-materials --flow-status verified --observed "实际观察到的弹窗字段和操作入口" --evidence "event:<真实事件ID>,state:<真实状态ID>"
python scripts/driver.py proto --proto-cmd flow --session S --flow-action update --flow-id acceptance --step-id accepted-result --flow-status unresolved --reason "提交分支尚未执行或结果未观察"
python scripts/driver.py proto --proto-cmd flow --session S --flow-action update --flow-id acceptance --step-id submit-result --flow-status unresolved --reason "本轮尚未执行提交分支；结果未验证"
python scripts/driver.py proto --proto-cmd tap     --session S --ref N [--action fill --text X] [--confirm] [--no-revert]
python scripts/driver.py proto --proto-cmd branch-close --session S [--ref N]                       # LLM 完成分支后显式关闭
python scripts/driver.py proto --proto-cmd scroll  --session S --task-id task_xxx --selector "<实际容器 CSS>" --axis y
python scripts/driver.py proto --proto-cmd note    --session S --page "页面名" --title "页面批注" --text "..."
python scripts/driver.py proto --proto-cmd emit    --session S --out "{目录}" [--project 代号] [--pages "页1" "页2"] [--force-incomplete --incomplete-reason "接受的具体缺口"]
python scripts/driver.py proto --proto-cmd status   --session S
python scripts/driver.py proto --proto-cmd coverage --session S   # 未验证关键流程与动作后未 scan 状态均会阻断完整 emit
python scripts/driver.py proto --proto-cmd resolve  --session S --task-id task_xxx --resolve-status unreachable --reason "ref 指向已显式排除页" --proof-json '{"kind":"scope_exclusion","target_page":"已排除页面名","href":"#/exact-route"}'
python scripts/driver.py procs --session S   # 只读：列出命令行含本会话标记的进程（browser/驱动/子进程）
python scripts/driver.py kill  --session S --pid <PID>   # 校验式终止单个会话内进程；会话外 PID 一律拒绝
```

---

## 与 proto-spec.md 的分工

- 本文件：流程编排、铁律、命令速查（何时做什么、不可逾越的约束）；
- `references/proto-spec.md`：数据与产物规格（快照 schema 字段、tap 卡片字段、proto/ 目录与 MD/HTML 格式、截图三分类判定、全遍历细则、排除机制、会话文件）。
