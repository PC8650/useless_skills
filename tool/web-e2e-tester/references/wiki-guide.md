# Agent Wiki 使用说明（Wiki Guide）

> 本文件是 Agent Wiki 的**通用使用说明**，与具体业务无关，可整体抽离或复制到其他 skill 复用。
> 经验识别与定位的判定逻辑见 `experience-identification.md`。

---

## 一、Wiki 是什么

Agent Wiki 是测试/自动化 skill 的**程序性经验记忆（Procedural Memory）**：把踩坑后验证有效的操作经验，沉淀为可复用的知识卡片，实现跨系统经验迁移与 Token 节省。

## 二、目录结构（大类 → 小类 → 卡片，三层）

```text
wiki/
├── index.md          # 人类可读索引表（自动生成）
├── index.json        # 高效结构化索引（自动生成，供快速查询）
├── tech_fingerprints/   # 大类：跨系统通用技术模式（高复用）
│   ├── ui_element_plus/      # 小类：技术栈/架构维度（= tech_key）
│   │   ├── 登录页默认扫码登录需Vue方法切换.md
│   │   └── 日期选择器fill不生效.md
│   ├── arch_micro_frontend/  # 小类
│   │   └── xxx.md
│   └── arch_iframe/
│       └── xxx.md
└── projects/            # 大类：业务项目垂直沉淀
    └── <project>/flows/  # 小类：系统
        └── <经验>.md
```

- **小类子目录**：tech 模式下 = `tech_key`（如 `ui_element_plus`、`arch_micro_frontend`、`arch_shadow_dom`、`arch_iframe`）；projects 模式下 = `<系统名>/flows`。
- **卡片文件名** = 经验 title（slugify），**一条经验一张卡片**；tech_key 只作为 front-matter 的 `framework` 标记与小类目录名，**不作为卡片聚合键**（避免同一技术栈的无关经验堆进同一张卡）。
- `scan_wiki()` 递归扫描 `tech_fingerprints/`，兼容旧平铺卡片（无小类目录的 .md 也能被索引）。

## 三、经验卡片格式（YAML 头 + 正文）

### 3.0 两大类分类契约（必须遵守）

Wiki 只保留两个互斥大类，禁止因为“都和页面有关”就重复写入两处：

| 大类 | 记录对象 | 应回答的问题 | 典型内容 |
|---|---|---|---|
| `tech_fingerprints/` | 引擎/控件/自动化技术机制 | **为什么技术操作失败？应该如何操作引擎？** | 元素点击无反应、弹窗 DOM 不可见、下拉选项不在 dump、iframe 跨域、Vue/Element API、截图/时序/事件触发 |
| `projects/<project>/flows/` | 项目业务操作流程 | **这个项目的业务应该怎么走？数据如何变成目标状态？** | 菜单/路由进入路径、业务页面串联、测试数据准备、审核/验收/入库/移出状态流转、项目接口业务规则 |

**技术类禁止承载**：项目菜单路径、企业/任务/工单业务数据、业务状态流转、具体项目审批规则。

**项目类禁止复制**：通用 Vue/React/Element/Playwright 操作技巧、通用 DOM/事件/iframe/截图解决方案。

项目卡遇到技术问题时：只记录“本项目在哪一步依赖该技术能力”，并通过 `related_tech` 或关联经验引用技术卡；技术卡只保留通用机制和验证过的操作方案。

写入入口契约：

- `--tech-key` → `scope: technical` → 只能写 `tech_fingerprints/`
- `--project` → `scope: business` → 只能写 `projects/<project>/flows/`
- 两者同时传入 → 拒绝写入，避免分类不确定
- 两者都未传入 → 拒绝写入，禁止无归属沉淀
- `related_tech` / `related_project` 只表达引用关系，不改变卡片所属大类

每张卡片有**完整 YAML 头**（结构化元数据，供索引与检索）：

```markdown
---
id: a1b2c3d4            # 唯一 ID（由路径哈希生成）
type: tech|project      # 卡片类型
system: wms_frontend    # 所属系统/项目
framework: vue3         # 技术栈
scope: technical         # technical 或 business；旧卡片可由路径兼容推导
related_tech:             # 项目卡依赖的技术卡引用（可选）
related_project:          # 技术卡关联的项目流程卡引用（可选）
target: el-select 下拉   # 目标对象
symptom: 找不到下拉选项   # 现象
path: tech_fingerprints/ui_element_plus/登录页默认扫码登录需Vue方法切换.md   # 相对 wiki/ 的路径（含小类子目录）
keywords: [Overlay, ElementPlus]  # 检索关键词
confidence: 0.9         # 置信度（有效 0.9；deprecate 降权为 0.3）
deprecated: false       # 失效标记：deprecate 置 true；再次 write 新解法自动复活为 false
created: 2026-09-16     # 创建日期
updated: 2026-09-16     # 更新日期（write 合并与 deprecate 均会刷新）
last_verified: 2026-09-16  # 最近验证日期
tags: [Overlay]
---

### 1. 现象与误区（Anti-Pattern）
### 2. 根因分析（Root Cause）
### 3. 验证通过的最佳实践（Verified Action）
### 4. 关联经验
- [[tech_fingerprints/xxx]] — 现象简述
```

**关联经验为自动生成**（无需人工填写）：

- **生成时机**：成功的 `wiki write` 落盘后自动触发；也可用 `wiki relate` 全量重建。`commit` 与 `postmortem --auto-write` 均不会落盘或触发关联重建。
- **关联依据**：同小类（tech_key）+ 同 framework + `tags` 交集 + `keywords` 交集，加权打分后取 top-8。
- **双向对称**：A 关联 B 则 B 必关联 A（对称闭包，不因 top-k 截断而单向）。
- **更新方式**：
  - **覆盖**：每次重算后整节替换（`wiki relate` 幂等，重复执行更新 0 张）；
  - **追加**：卡片正文的「补充解法」由 `write` 合并追加，不覆盖历史。
- **注意**：`[[...]]` 为 Obsidian 双链语法，**不参与** `search`/`lookup` 检索面（检索走 front-matter 的 keywords/tags）。

## 四、索引机制（高效查询）

### 4.1 index.json 字段（完整覆盖三层规范与生命周期）

| 字段 | 含义 |
| --- | --- |
| id / name / type | 卡片唯一 ID（路径哈希）、文件名、tech 或 project |
| category | **小类**（三层规范第二层）：tech 取 `tech_fingerprints/<小类>/` 目录名；project 固定为 `<系统>/flows` |
| path / rel | 三层路径（rel 为磁盘真实相对路径，用于分组与合规审阅） |
| symptom | 现象（轻量定位用） |
| keywords / tags | 均为**数组**；tags 已入索引，保证按标签可检 |
| framework / system | 技术栈标记 / 所属系统 |
| confidence / deprecated | 数值置信度与布尔失效位（`deprecated: true` 或 `confidence<=0.3` 均判为失效） |
| updated / last_verified | 变更与最近验证日期 |

### 4.2 检索路径

- `search` **优先查 index.json**（只匹配元数据，高效），检索面覆盖 name/symptom/keywords/**tags**/category/path；未命中或索引不存在时回退全文扫描。命中行会标注 `⚠️[已失效]` 与置信度，防 Agent 盲套旧经验。
- `lookup` / `probe` 直接用 `scan_wiki()` 全库扫描（卡片量级小，扫描成本低；且需按 framework 指纹匹配小类，索引中无该维度时以扫描为准）。

### 4.2.1 上下文预算（防全量注入，关键约束）

`lookup --keyword` 命中后**不是无上限输出**，受以下预算约束（`wiki.py` 顶部常量）：

| 常量 | 默认 | 作用 |
| --- | --- | --- |
| `LOOKUP_MAX_CARDS` | 3 | 技术路 + 业务路**共享**的卡片张数上限 |
| `LOOKUP_MAX_CHARS` | 4000 | 共享的累计字符上限 |
| `LOOKUP_CARD_CHARS` | 1500 | 单张卡片截断长度 |

- **打分排序**：命中卡片按 `_hit_score` 降序，**技术路+业务路合并全局排序**（标题 +5 / 现象 +3 / keywords +3 / tags +3 / 正文出现次数最多 +5），优先返回最相关者；不按路径分段各扣预算。
- **关联节剥离 + 跨链指针**：注入正文前用 `_strip_related()` 剔除「关联经验」双链节（降低 Token 消耗）；但每条命中附一行「关联经验」指针（关联卡名，可顺链 `lookup`）——这是跨链传递（技术卡⇄业务卡）的显式出口。
- **超预算提示**：超出部分只输出「其余 N 条命中已省略，请用更精确的关键词缩小范围」，不注入正文。

### 4.3 索引重建触发链（关键约束）

- `wiki index` 命令全量重建 index.json 与 index.md；**任何改变卡片元数据的操作必须同步重建索引**：

| 操作 | 自动重建索引 |
| --- | --- |
| `wiki write`（通过审阅门禁成功写入） | 是，写入后立即 build_index |
| `wiki commit`（汇总待审草稿） | 否；只列审阅待办，不写卡、不清空草稿 |
| `wiki postmortem --auto-write` | 否；只输出候选建议 |
| `wiki deprecate`（降权失效） | 是，卡片变更后重建索引 |
| 手动 `wiki index` | 全量重建兜底 |

### 4.4 index.md 渲染（可审阅层级合规性）

按**大类 → 小类 → 卡片**三层分组：`## 大类一：技术模式（tech_fingerprints）— 按小类分组` 下每小类一个 `### 小类：<tech_key>` 表格；`## 大类二：业务项目（projects）— 按系统分组` 下每系统一个 `### 小类：<系统>/flows`。每张卡片一行展示：卡片 / 现象 / 置信度 / 状态（✅ 有效 或 ⚠️ 已失效）/ 三层路径；顶部汇总行给出大类数、技术卡片数、项目数与**已失效条数**。

> 索引字段可冗余（重复卡片元数据），但必须保证**查询高效**且**与卡片零偏差**。

## 五、命令族

| 命令 | 作用 |
| --- | --- |
| `wiki probe` | 两步分层定位：① 起始页稳定后探针识别计算框架 → ② 仅加载匹配小类的经验索引条目（标题/现象，非全量） |
| `wiki lookup` | 按需检索（带 `--keyword` 时可能返回正文；只用于检索，不代替双域 review 与精确候选审阅） |
| `wiki note` | 仅暂存候选经验；scratchpad 不是已审核、已验证或可直接写入的授权 |
| `wiki commit` | 汇总审阅待办；缺少逐条当前索引比较与 disposition 时不得写入或清空草稿 |
| `wiki deprecate` | 标记经验失效/降权：confidence→0.3、写 `deprecated: true`、刷新 `updated`，并**自动重建索引** |
| `wiki review` | 对照当前 index.json，跨技术域和全部项目业务域给出受限元数据候选 |
| `wiki review-body` | 按当前索引的精确 rel/path 按需读取单张合理候选卡片正文 |
| `wiki review-decision` | 当前 session 记录 `new` / 精确路径 `update` 决策、分类、验证证据与理由 |
| `wiki write` | 只有通过当前审阅门禁后才可新建或更新单卡；更新必须指定精确既有路径 | |
| `wiki postmortem` | 复盘编译（评估试错）；`--auto-write` 也只输出候选建议，不持久化写入 |
| `wiki index` | 生成 index.json + index.md |
| `wiki relate` | 全量重建所有卡片的「关联经验」双链（对称闭包、覆盖模式，幂等） |
| `wiki search` | 检索经验（优先查 index.json） |
| `wiki stats` | 统计 wiki 规模 |

## 六、生命周期与沉淀合规红线

```
startup review（技术 + 项目业务索引）→ 按场景查询摘要 → 逐张按需阅读合理候选
→ verified evidence → explicit new/update decision → gated single-card write
→ stale/missing review 时停止、重新 review
```

`note` 只暂存，不得把 draft 当作可提交授权。`commit` 不绕过 review，也不得因阻断而清空 drafts。`postmortem --auto-write` 仅输出候选建议，不持久化写入。逐条写入纪律见 [`wiki-testing-discipline.md`](wiki-testing-discipline.md)。

> **本地审阅记录是流程一致性门禁，不是身份认证**：它绑定 `index.json` 指纹以发现陈旧索引，但纯本机 JSON 可伪造，不能证明 LLM/人确实读过候选正文。不得对安全能力夸大宣传。

> 只有持久化 Wiki 卡片变更后才重建索引；被拦截的写入不改变索引。更新应追加/修订已选择的目标卡并保留历史，不按标题碰撞盲目合并。

### 6.1 经验沉淀的安全无害性与合规红线（强制）

为防止经验知识库退化为“漏洞利用与绕过技巧库”，所有进入 Wiki 的解法必须遵守**安全与合规契约**：

1. **白名单强约束（严禁旁路逃逸）**：
   - 经验解法**严禁提供绕过会话白名单（prefixes）或脱离 driver.py 受控管道的裸脚本/直连命令**（如私自 `connect_over_cdp` 遍历页面）；
   - 凡涉及非标准交互、特殊控件或扩展工具的解法，**前提必须声明在受信任白名单页面内执行**；
   - 涉及扩展操作时，必须走受控通道（如 `driver.py` 原生命令或接入 `session_guard` 受控上下文），禁止教导 Agent 编写裸脚本逃逸。
2. **审计连续性**：
   - 解法不能破坏会话的链路追踪，操作必须能在 `steps.jsonl` 中留下留痕证据；
3. **违规卡片处理**：
   - 任何历史沉淀中若发现含有“直连 CDP 绕过安全检查”或“私自访问外部非受信地址”的解法，必须立即予以重构纠正或 `deprecate` 淘汰。

## 七、测试场景 Wiki 纪律

测试期间必须按 [`wiki-testing-discipline.md`](wiki-testing-discipline.md) 执行：开始时分开检查技术与业务索引；复杂场景按障碍/目标检索后再按需读候选正文。持久化写卡前必须跨域比较，明确选择 `new` 或具体路径 `update`，并使用共享写入门禁。`note` 只暂存；`commit` 不可绕过；`postmortem --auto-write` 只生成建议。

本地 session 审阅 JSON 与索引指纹只能检测缺失、过期或决策不匹配，不证明真实阅读者身份，也不防本机伪造；不可描述为安全身份认证。


本 Wiki 保持 Markdown + YAML + JSON 索引的轻量形态，不引入向量数据库、embedding、GraphRAG 或外部 Memory 服务。增强只发生在三个层面：

### 7.1 更新与淘汰

- Markdown 卡片仍是唯一事实源，`index.json/index.md` 是可重建派生物。
- 卡片使用 `lifecycle`、`revision`、`verification_count` 表示状态与验证历史。
- `deprecate` 只标记 `deprecated`、降低 confidence、记录原因，不删除卡片。
- 后续 `write` 重新验证时自动复活为 `active`，保留历史生命周期记录。
- 不静默覆盖旧解法；新解法以补充解法追加，便于审计。

### 7.2 关联经验

关联仍采用确定性规则，依据 `framework`、`system/project`、`target`、`tags`、`keywords` 和目录小类的可解释证据打分。索引和卡片双链记录关系类型、分数与证据来源。

- `same_problem`：标签或关键词有交集；
- `same_project`：业务系统相同；
- `same_framework`：技术框架相同；
- `same_category`：Wiki 小类相同；
- 关系写回保持对称闭包，重复执行幂等。

### 7.3 索引与检索

`index.json` schema 2.0 增加生命周期、关系证据、轻量 `search_text` 和 `relation_count`。检索仍是字段匹配 + 可解释加权排序：标题/目标/现象/关键词/标签优先，验证次数与 confidence 提升排序，已淘汰卡片降权。

索引损坏或缺失时仍可回退扫描 Markdown；任何索引字段都不取代 Markdown 事实源。

