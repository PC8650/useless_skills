# CodeGraph 1.6.4 行为与适用边界

> 记录 CLI 1.6.4 的命令接口、MCP `codegraph_explore` schema 和参数行为。项目相关的数量、输出体积、命中数和关系规模依赖代码库、索引内容及索引版本，不能视为固定基准。

## 1. 接口与索引

| 项目 | 行为 |
|:---|:---|
| CLI 版本 | `--version` 与 `version` 命令输出安装版本 |
| CLI 命令 | 包含 `implementations`、`cycles`、`install`、`uninstall`、`version`；完整列表见 `cli-commands.md` |
| MCP schema | `codegraph_explore` 接受必填 `query:string`、`projectPath:string`，可选 `maxFiles:number`；工具说明按索引规模设默认值：少于 150 个文件为 4，少于 500 为 5，其余为 8 |
| MCP 路径 | 已索引仓库根与其子目录可向上解析；未索引父目录不会向下搜索子项目；省略 `projectPath` 被 schema 拒绝 |
| 索引兼容 | status/MCP 可提示索引 extraction engine 落后；`status --strict` 成功不单独证明索引兼容 |
| 遥测 | CodeGraph 使用前关闭；`telemetry off` 保存关闭偏好并清除已缓冲、尚未发送的数据。独立 MCP server 的进程环境可用 `CODEGRAPH_TELEMETRY=0` 关闭遥测 |

MCP watcher 的触发条件、自动同步延迟与不同部署中的同步行为未确认。不能从索引兼容提示推断 watcher 行为。

## 2. CLI 命令行为

| 命令/参数 | 行为 |
|:---|:---|
| `query --kind` | 未知值可静默返回空；Java 方法使用 `method`，Java `function` 查询为空。大小写不同的搜索词可返回相同候选，近似拼写也可命中相似名称；没有固定编辑距离阈值证据 |
| `query --limit` | 限制搜索结果；0 返回空结果 |
| `callers/callees --limit` | 按 definition 限制 caller/callee 结果，并限制 JSON union；不是全局 definition 数量上限 |
| 符号查询 `-f/--file` | 文件未匹配时输出 warning 并回退显示所有定义 |
| `context --max-nodes` | 要求正整数；传 0 报错 |
| `node` 符号模式 | 加入 `--symbols-only`、`--offset`、`--limit` 后输出不变 |
| `node --file <path>` | 文件模式支持 `--symbols-only` 和 `--offset`/`--limit`；offset 0/-1 从开头开始，越界返回提示；limit 0/-1 不限制行数。路径放在 `--file` 之前的错误写法会报错或不被识别 |
| `files --max-depth` | tree 可有效限制深度；flat/grouped 不受该参数有效收窄 |
| `files` 输出规模 | 无范围调用输出大小依赖项目；`--no-metadata` 只隐藏语言、符号数等文件元数据，不会减少文件条目数 |
| `affected --filter` | filter 命中 changed file 本身时，该文件会作为 `affectedTests` 返回，`totalDependentsTraversed` 为 0 |
| `affected --depth` | 控制依赖遍历深度；0 遍历 0 个节点，负数返回 0 个测试结果但仍可能遍历节点。测试命中数取决于项目图谱和测试文件 |
| `affected --cross-tier` | 参数可用；额外跟踪可识别的客户端 HTTP 到服务 route、queue job 到 consumer、event 到 handler 等跨进程关系 |
| `explore --max-files` | CLI 传 0 与省略参数的结果一致；宽查询输出体积随参数非单调变化 |
| MCP `maxFiles` | 工具说明默认分档为 4/5/8；宽查询输出大小非单调。精确单文件查询不能验证默认值或硬上限 |
| JSON 输出 | `query/callers/callees/impact/implementations/affected/files/status` 的 help 声明 `-j/--json`；`explore/node/context` 不接受 `--json`（context 用 `--format json`）；`cycles` 的 help 也声明 `-j/--json` |
| 项目路径 | 大多数查询命令用 `-p/--path`；`status/cycles/init/sync/index/uninit/unlock` 用位置参数；`affected` 的项目路径用 `-p/--path`，changed files 为位置参数列表或 `--stdin` |
| 索引生命周期 | `init` 建索引；`sync` 增量收录新增/修改文件；`index` 从头重建并更新 extraction metadata；`unlock <path>` 无陈旧锁时返回无操作；`uninit` 删除 `.codegraph/` |
| `upgrade --check` | 查询并显示当前/最新版本，不安装升级；会发起网络请求 |
| `install --print-config` | 打印 MCP 配置片段并退出 |

`implementations`、`cycles`、JSON/quiet/stdin/cross-tier 等新增参数形状以各命令 `--help` 为准。结果数量、文件名、调用路径、循环数、实现数和输出体积随项目规模变化，不用于跨项目版本比较。

## 3. 版本比较边界

项目规模、内容、索引配置或 extraction version 不同，都会改变命中数、图关系、排序、输出体积和性能。若要把行为差异归因于 CodeGraph 版本，需使用相同代码快照、索引配置、查询与参数，并记录索引构建版本及 extraction version。条件不一致时分别描述观察，不推断版本因果。

## 4. 未执行的有副作用命令

- `daemon` 可能停止后台进程；仅核对帮助，未选择/停止运行中的进程。
- `install`/`uninstall` 会更改 Agent 配置；仅核对帮助，未改配置。`install --print-config` 是只打印配置的例外。
- `telemetry on` 会改变用户偏好，未执行。
- `upgrade` 安装/强制重装会更改 CLI 安装，未执行；只运行 `upgrade --check`。
- `unlock` 在没有陈旧锁的项目中验证了无操作返回；存在锁时实际移除文件的路径未构造。

完整参数见 `params-quickref.md`；注意事项见 `pitfalls.md`；命令和副作用见 `cli-commands.md`。
