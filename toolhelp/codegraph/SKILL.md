---
name: codegraph
description: Query the CodeGraph knowledge graph (codegraph_explore MCP tool) to explore code architecture, trace call chains (callers/callees), assess change impact (blast radius), locate symbols/routers/interfaces, investigate bugs, or manage index status via the codegraph CLI.
---

# CodeGraph 使用指南

这是面向 CodeGraph CLI/MCP 的本地代码图谱使用与复测指南。它帮助 AI 助手校准接口、理解调用关系、控制查询规模，并明确测试和索引兼容边界。

## 1. 通道选择

### 遥测前置步骤（MCP 与 CLI 共用）

无论使用 MCP 还是 CLI，**遥测关闭是首要操作**，不得先执行 CodeGraph 查询。

1. **CLI：**运行 `<CodeGraph CLI> telemetry off`，然后运行 `<CodeGraph CLI> telemetry status`；状态必须显示 disabled。
2. **MCP：**在该服务的 MCP 配置项中加入环境设置 `"CODEGRAPH_TELEMETRY": "0"`。修改后必须停止旧 MCP 进程并重启该服务；确认旧进程已退出且新进程已启动后，再发起一条窄范围查询验证服务可用。仅改配置、不重启，不算完成关闭步骤。
3. CLI 与 MCP 状态分别核验；不得用 CLI status 代替 MCP 核验。当前 MCP 没有遥测 status 查询接口时，服务启动和查询成功只证明服务可用，不能表述为 MCP 遥测状态已由返回值确认。

### CLI（首选通道）

默认用 CodeGraph CLI 查询。定位顺序：先查运行环境提供的专用 CLI 路径设置；再查运行环境提供的 MCP 服务清单/配置中的 CodeGraph `command` 与 `args`，从中识别 CLI 可执行文件和 MCP 服务参数；最后只读检查当前 shell 的 `PATH`。不要把 `serve --mcp` 等服务参数附加到 CLI 子命令，不做全盘递归搜索；仍无法定位时询问用户，不猜路径。

用 `$CG` 表示定位到的 CLI 命令前缀。若配置将可执行文件和固定参数分开，应保留参数数组；不要用 `eval` 拼接执行字符串。参数按当前 shell 原生规则传递。

完成遥测前置步骤后，检查版本、帮助与索引状态：

```text
<CodeGraph CLI> --version
<CodeGraph CLI> <command> --help
<CodeGraph CLI> status <project-root>
```

查询和运维参数按各命令 `--help` 核验。常见查询命令一般用 `-p/--path <path>`；`status`、`init`、`sync`、`index`、`uninit`、`unlock`、`cycles` 使用位置路径。`affected` 的项目根仍用 `-p/--path`，changed files 另外用位置参数或 `--stdin`。

### MCP（可选通道）

只有在运行环境明确配置并启用 CodeGraph MCP、且当前会话实际挂载该工具以及用户明确要求时，才将 MCP 用作可选查询通道。使用前检查工具名和输入 schema；不要假定特定 SDK、配置位置或调用包装。

若 MCP 服务配置中没有遥测关闭项，必须先在其环境配置中添加 `"CODEGRAPH_TELEMETRY": "0"`，停止旧 MCP 进程并重启；确认旧进程退出、新进程启动后，才能进行 CodeGraph 查询。已有该值时，也要确认服务进程是在配置后启动的。

当前 `codegraph_explore` schema 将 `query`、`projectPath` 声明为必填，`maxFiles` 声明为可选。`maxFiles` 省略默认值未实测；实际返回文件数依 query 候选而定，响应还可能截断。仅传具体已索引项目根或子目录；父目录不会向下选择子项目。MCP 无 telemetry status API 时，不要用查询成功代替遥测状态核验。


## 2. 项目与索引

1. 用户明确给出的项目路径优先；否则依据当前目录和项目边界确定，不猜测多项目目标。
2. 查询前运行 `status` 或读取 MCP 的索引提示，确认目标仓库及索引状态。
3. MCP 可直接提供代码探索；CLI 还提供 callers/callees、impact、implementations、affected、cycles 等命令。
4. `status` 的 up-to-date 状态不代表索引由当前 extraction engine 构建。检查 JSON/文本中的 `builtWithVersion`、`currentExtractionVersion`、`reindexRecommended` 或兼容性警告。已校准测试中，重建后这三项分别显示当前版本、当前 extraction version 和无需重建；`status --strict` 通过也不单独证明旧索引与当前 extraction engine 匹配。
5. `init`/`index`、增量 `sync`、删除索引的 `uninit`、清除锁的 `unlock` 都会改变本地状态。先说明目标及后果并取得用户决定；不要因为版本提示自行重建。此要求不覆盖本文件遥测前置步骤中明确规定的 `telemetry off`。
6. MCP watcher 的触发条件、同步延迟和部署差异未确认。CLI 查询前如索引可能过期，先查帮助/状态；`sync` 会写索引，执行前说明影响并取得用户决定。

## 3. 参考文档索引

| 文档 | 用途 |
|:---|:---|
| `references/cli-commands.md` | CLI 命令全集与副作用地图；回答“命令做什么、路径/参数怎么放、是否会写/删/联网/启停” |
| `references/params-quickref.md` | MCP/CLI 参数速查和组合入口；回答“参数在哪些命令有效、如何组合、哪些参数有同名异义” |
| `references/usage-guide.md` | 查询收窄、单仓流程、跨仓契约中继与图能力不足时的补偿办法；回答“如何组合多次单仓查询而不冒充跨仓聚合” |
| `references/pitfalls.md` | 已观测陷阱的症状→原因→纠正方式；每一条应能回指 measurements 中的实测 |
| `references/measurements.md` | 唯一实测账本：记版本、环境条件、参数组合、返回结构/数值、exit code、规模/截断、未测边界；不能以 help/schema 说明替代结果 |

只有当命令清单、参数用法、实测依据、操作流程和补偿边界五者一致，指南才具有可执行价值。若某项未经实跑，明确列作未测；不以“常见行为”“按 help 推测”补空。

## 4. 版本兼容

本指南以 CLI 1.6.7 和当前挂载的 `codegraph_explore` schema 为校准基线，不把历史参数表视作固定契约。版本、参数、schema、默认值或索引兼容提示可能变化；使用其他版本或宿主时，先查询版本、各命令 `--help` 和 MCP schema，再按 `references/measurements.md` 逐项重测。区分帮助声明、既有实测和本次实测，不假定旧实测仍成立。
