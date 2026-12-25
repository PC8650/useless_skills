# CodeGraph Skill

## 1. 简介与上游

[CodeGraph](https://github.com/colbymchenry/codegraph) 是面向本地代码知识图谱分析的工具。本 Skill 为其 CLI/MCP 提供 AI 可执行的使用步骤、参数说明、跨仓分析流程与经过实际复测的限制记录。版本或 schema 变化后，应按本 README 的升级复测模板重新校准。

- Skill 主文件：[`SKILL.md`](SKILL.md)
- 当前实测账本：[`references/measurements.md`](references/measurements.md)

## 2. 遥测分析与观察边界

### 静态调用流程

- CLI 命令与 MCP 工具调用各自在进程内检查遥测状态；启用时把 usage/lifecycle 事件先累加到内存。
- flush 或进程退出处理尝试将事件写入本地 JSONL queue；发送时会 claim 队列并通过 HTTPS POST 发送；失败时尝试回存未成功发送的事件。
- CLI 关闭逻辑保存 disabled 偏好、清除本进程内存 pending，并尝试删除 queue/claim 文件。MCP tool usage 在返回结果后记录；MCP 启动时检查状态，只有 enabled 才启动 telemetry interval。
- CLI 和 MCP 是不同进程：saved preference 可在后续状态检查读取，但进程环境彼此独立；改变 MCP 进程环境配置后需停止旧进程并重启服务。
- MCP 启动还可能执行独立版本更新检查；这不属于 telemetry，不能把所有进程网络活动都归为遥测。

### 本次观察

- CLI 关闭后，CLI status 显示 disabled；本地偏好记录为 disabled。
- 查询前后该偏好文件的大小和修改时间未变化；当时枚举到的遥测目录中未见 JSONL queue/claim 文件。
- MCP 查询成功；重做的同步采样窗口内，已识别的 CodeGraph 进程在 7 个离散 TCP 快照中均未显示连接。
- 同期整机网卡累计值有变化，但无法归因给 CodeGraph/MCP。
- 首次采样脚本因变量名冲突未完成进程级查询；随后已修正并重做，首次失败不计作“无连接”证据。

### 观察边界

- MCP 无 telemetry status API；查询成功只证明服务可用，不证明遥测状态已由 MCP 返回值核验。
- 离散 TCP 快照不能排除采样间短连接、其它协议或其他进程流量；没有 payload 捕获就不能断言远端实际收到什么。
- 配置文件只证明 saved preference；指定目录某时点未见 queue 文件，不证明所有位置或进程内存没有 pending。
- 关闭逻辑会阻止后续记录/flush，并在批次发送前复核状态；源码没有证明已经开始的 HTTPS 请求必定被即时取消。
- 本次支持的结论是“偏好设为关闭，所采样时刻未见目标 PID TCP 连接”；不支持“所有时段、协议和路径均没有遥测出站”。

## 3. Skill 文件职责

| 文件 | 解决的问题 |
|---|---|
| [`SKILL.md`](SKILL.md) | AI 的主流程：遥测关闭、通道选择、索引检查、查询前校准、版本变化时重测原则。 |
| [`references/cli-commands.md`](references/cli-commands.md) | CLI 命令全集、参数位置、用途及写入、删除、联网、进程等操作影响。 |
| [`references/params-quickref.md`](references/params-quickref.md) | MCP/CLI 参数速查、同名参数的命令差异、常见组合入口。 |
| [`references/usage-guide.md`](references/usage-guide.md) | 查询收窄、单仓调用链、跨仓契约中继、图谱无法覆盖时的停止/补偿边界。 |
| [`references/pitfalls.md`](references/pitfalls.md) | 已确认陷阱的症状、实测结果和纠正动作；条目应有 measurements 实测依据。 |
| [`references/measurements.md`](references/measurements.md) | 唯一测试账本：版本/索引条件、参数组合、返回结构、退出码、规模/截断及未测项。帮助或 schema 声明不能替代实际结果。 |

工作时先按 `SKILL.md`；查询流程看 `usage-guide.md`；查命令看 `cli-commands.md`；查参数和陷阱看 `params-quickref.md` / `pitfalls.md`；确认“是否真的测过”看 `measurements.md`。

## 4. 升级复测提示词模板

以下提示词用于 CodeGraph 或本 Skill 版本、MCP schema、宿主调用层发生变化后开展完整复测。应逐条登记实测证据、未测/不可观测原因；不得仅凭帮助、schema、返回摘要或一次成功调用宣称覆盖。

```text
请对 CodeGraph 进行升级后全量复测，并同步更新其指导 Skill。

目标版本/运行环境：<填写；不确定则先探测>
靶场项目：<填写多个可索引且允许只读分析的仓库>
Skill 目录：<填写待更新的 Skill 根目录>

一、先建立测试前置条件
1. 先读取并理解主 Skill 及全部引用文件的职责、结构与交叉引用。
2. 首要操作是关闭遥测：
   - CLI：执行 `telemetry off`，再执行 `telemetry status`；确认 disabled。
   - MCP：在服务配置的 env 中设置 `CODEGRAPH_TELEMETRY=0`；配置变更后必须停止旧 MCP server 并重启。确认旧进程退出/新进程启动后再查询；只查询成功不能证明 MCP 遥测状态已核验。
3. 读取 CLI 版本、全局 help、所有子命令 help；读取当前 MCP 工具名、完整 schema 和宿主实际可调用的参数形状。
4. 对全部靶场分别记录 CLI status JSON/strict 和 MCP 索引提示；确认 built version、extraction version、pending、parse errors。若需重建索引，先核对 writer/进程与影响，并取得对应操作授权后再执行，重建后复核状态。跨仓查询必须记录每一仓索引版本与路径。

二、建立穷举式覆盖矩阵
针对**每个 CLI 子命令**与**每个 MCP 工具/参数**登记：
- 参数类型/必填/默认声明、短长选项别名、位置参数、路径参数、互相依赖和同名参数在不同命令下的含义。
- 合法参数的单项与组合：至少覆盖路径、JSON/markdown/text、范围/深度、filter/pattern/test 过滤、quiet/stdin、`--no-code` 等可组合选项。
- 边界与异常值：缺省、空字符串/空白、0、负数、1、最大帮助值、超最大值、小数、非数字、未知 enum/kind、未知 option、重复/冲突参数、文件/目录不存在、项目未初始化、file filter miss。
- 每次记录完整命令或 tool args、stdout/stderr、exit code 或 MCP error/result、响应 JSON 顶层和嵌套字段、实际匹配 definitions/files/relationships、warning/fallback/truncation 标记。
- 必须区分：help/schema 声明、实际响应、宿主 UI 层限制、CLI/服务端限制。没有实际发送的输入要标“未测”；schema 无法表达的输入要标“入口拒绝/未进入服务端”，不能写成服务端已测。

三、规模上限与截断
1. 对同一 query/同一索引逐档改变 limit、depth、maxFiles/max-files、max-nodes、node offset/limit、files filter/pattern/max-depth，记录响应字节/字符、记录数、定义数、返回文件数及候选总量。
2. 使用有限且安全的列表范围测试；宽 query 仅按需测试。区分 API/CLI 自身返回截断、MCP 工具输出截断、宿主聊天界面截断；保存截断标记和观察点，不能凭部分输出推断服务端最大值。
3. 检查参数值是否真实约束结果、是否夹到边界、静默回退、变成默认值、扩大结果或被忽略。测试高值不等于已找到硬上限。

四、正反/异常与组合使用
- 每项至少对照合法基线、关键边界值和非法值；每组只改变一个变量，再测试明确组合，避免无法归因。
- 测试同名短选项/长选项在不同命令上的语义；验证未知参数是否报错、warning、fallback 或 exit 0 的假成功。
- 跨仓用契约中继：在调用方提取 route/RPC/message/schema 等精确契约，再到提供方查 route/consumer/实现，必要时继续到前端/第三仓。明确区分图内关系与人工拼接推论；CodeGraph 没有跨仓聚合图时不得冒称原生跨仓调用链。
- 记录 CodeGraph 无法支持的查询，并说明受控补偿方法/停止条件；不得用猜测、全仓泛搜、网络探测或运行业务服务补齐证据。

五、遥测关闭专项（需与普通 API 测试分别记录）
- 静态核对 CLI 和 MCP 的关闭入口、状态来源与配置生效方式；CLI off 后以 status 核验，MCP 配置关闭项后必须停止旧进程并重启，再核对旧进程退出/新进程启动和窄查询可用。
- MCP 无 telemetry status API 时，服务可用不等于遥测状态已核验；配置已写也不等于运行进程已采用。
- 若延伸到详细源码、缓存或网络观察，应独立记录详细调用链与边界；把 telemetry 和 update-check 分开，不用系统流量归因单一进程，不查看/传播敏感 payload。


六、更新 Skill 文档
- 保留现有文件和章节结构；仅按证据更正或补内容。
- 明确每个文件的职责：主流程、CLI 命令、副作用、参数速查、查询流程/跨仓补偿、P1–P12 陷阱、唯一实测账本。
- 只写已实测结论；help/schema-only 与未测项单列。每项要能从 measurements 找到可复核参数、结果、状态码和规模证据。
- 保留版本迁移/参数可能变化/环境校准声明；以本次实际版本为主视角。
- 脱敏：不得写靶场仓库名、真实业务代码/符号/变量、本机路径、用户目录、凭据或 token；宿主/agent 解耦，不假设特定产品。
- 删除无依据的“保证、立即、固定上限、默认值已验证”等绝对措辞；对不可观测项明确写未测及原因。

七、交付
1. 列出每个命令/参数组的 PASS / FAIL / 未测 / 不可观测及证据位置。
2. 列出调用结构、字段、退出码、规模/截断、异常 fallback 和跨仓中继结果。
3. 明确哪些高影响命令没有执行及原因。
4. 更新所有相关 Skill 文件后核对结构、链接、脱敏、版本号、重复或矛盾结论。
5. 对最终文件做完整性预检；如测试覆盖未全面，明确列缺口，不得称“全 API/参数已全部测完”。
```

## 当前校准说明

当前校准基线和实测缺口以 `references/measurements.md` 为准。MCP 遥测 status API、maxFiles 省略默认值、硬响应上限及所有参数笛卡尔积等未测项，不可因 README 有复测模板而被误认为已解决。
