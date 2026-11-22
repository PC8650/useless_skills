# CodeGraph CLI 命令与运维参考

> 适用 CLI 1.6.4。参数以执行环境的 `codegraph <command> --help` 为准。查询结果数量与体积依项目内容和索引状态变化，不应把某个项目上的结果规模当成固定值。

## 1. 定位 CLI 与首次使用

按以下顺序定位 CodeGraph CLI，并将结果记作 `$CG`。MCP/CLI 共用的遥测前置流程以主文件 [SKILL.md](../SKILL.md) 的「遥测前置步骤」为唯一规则来源；关闭遥测会修改偏好并清除已缓冲、尚未发送的数据。

1. 检查 `CODEGRAPH_BIN`；若设置且指向可执行入口，优先使用。
2. 查看运行时暴露的 MCP server 清单/配置，定位 CodeGraph 服务的 `command` 和 `args`。宿主配置路径及字段结构不同，不假定固定位置。服务命令可能用于启动 MCP server；提取 CodeGraph 可执行入口时区分可执行文件与服务参数，不要将 `serve --mcp` 等参数直接套到 CLI 子命令上。
3. 在当前 shell 的 `PATH` 中只读查找（例如 POSIX shell 的 `command -v codegraph` 或 Windows shell 的 `where codegraph`）。不要全盘递归搜索。
4. 仍无法定位时，询问用户提供路径或安装方式。

配置把命令与参数分开时，应以参数数组调用，避免拼接后经 `eval` 执行。所有子命令参数再用 `"$CG" <command> --help` 核对。从项目根目录运行时可省略支持 `-p/--path` 的查询命令路径选项；从其他目录运行时按 help 要求传项目路径，位置参数命令不要误用 `-p`。

遥测命令的执行顺序和用户告知要求统一遵循主文件 [SKILL.md](../SKILL.md) 的「遥测前置步骤」。

## 2. 命令速查

| 命令 | 命令作用 | 路径、输入与主要参数 | 副作用与使用注意 |
|:---|:---|:---|:---|
| `explore <query...>` | 综合探索某个代码区域，返回相关符号源码和调用路径；适合先理解流程/架构 | 项目用 `-p/--path <path>`；query 可为符号、文件名或短描述；`--max-files <n>` 限制源码文件数，CLI help 未声明默认值 | 只读；CLI 不支持 `--json`。先提高 query 精度，max-files 不保证输出体积单调下降 |
| `query <search>` | 按名称搜索符号、文件和其他图节点 | 项目用 `-p/--path`；`-l/--limit` 默认 10；`-k/--kind` 按节点类型筛选；`-j/--json` 输出 JSON | 只读；未知 kind 可静默返回空。空结果不能单独证明符号不存在 |
| `context <task...>` | 根据任务组装相关符号、关系和代码块 | 项目用 `-p/--path`；`-n/--max-nodes` 限制符号数且必须为正整数；`--no-code` 省略代码块；`-f/--format markdown\|json` 选输出格式 | 只读；不接受 `--json`，JSON 要写 `--format json` |
| `node [name]` | 查看一个符号的定义及调用路径；或读取文件内容、符号表和依赖方 | 符号或文件模式都可用 `-p/--path`。文件模式写 `node --file <file>`；`--symbols-only` 只输出符号映射，`--offset` 从 1-based 行开始，`--limit` 限制行数 | 只读；文件参数仅在文件模式生效；不支持 `--json`。路径必须作为 `--file` 的值 |
| `callers <symbol>` | 找出调用指定函数/方法的上游函数/方法 | 项目用 `-p/--path`；同名定义用 `-f/--file <path>` 限定；`-l/--limit` 默认 20，限制每个 definition 的 caller 数；`-j/--json` 输出 JSON | 只读；`-f` 未匹配会 warning 并回退显示全部定义；limit 不是全局 definition 数量上限 |
| `callees <symbol>` | 找出指定函数/方法调用的下游函数/方法 | 与 `callers` 相同：`-p` 指项目，`-f` 限定定义，`-l` 默认 20 且按 definition 限制，`-j` 输出 JSON | 只读；`-f` 未匹配会 warning 并回退显示全部定义 |
| `impact <symbol>` | 追踪修改符号影响到的图节点/代码范围 | 项目用 `-p/--path`；`-f/--file` 收窄同名定义；`-d/--depth` 默认 2；`-j/--json` 输出 JSON | 只读；`-f` 未匹配会 warning 并回退显示全部定义；depth 越大遍历范围通常越广 |
| `implementations <symbol>` | 查找实现或继承指定类型的类型 | 项目用 `-p/--path`；`-f/--file` 收窄同名定义；`-d/--depth` 为 1–6、默认 1（直接实现者）；`-j/--json` 输出 JSON | 只读；`-f` 未匹配会 warning 并回退显示全部定义 |
| `affected [files...]` | 根据一个或多个 changed source files 查找受影响的测试文件 | 项目根用 `-p/--path`；changed files 用位置参数列表或 `--stdin`（每行一个路径）；`-d/--depth` 默认 5，限制依赖遍历层数；`-f/--filter <glob>` 定义哪些文件计作 test；`-q` 仅输出路径；`--cross-tier` 额外跨 HTTP route、队列 consumer、event handler 等边界跟踪 | 只读；`--filter` 不是项目路径参数。glob 命中 changed file 本身时可能把它作为 affected test 返回并短路依赖遍历；JSON 的 `affectedTests` 和 `totalDependentsTraversed` 用于识别该情形。depth 改变可达范围；零测试结果不代表没有依赖节点。
| `files` | 从索引列出项目文件结构 | 项目用 `-p/--path`；`--filter` 限目录，`--pattern` 限 glob；`--tests`/`--no-tests` 过滤测试文件；`--format` 为 tree（默认）、flat、grouped、package；`--max-depth` 限 tree 深度；`--no-metadata` 隐藏文件元数据 | 只读；无范围输出可能很大；flat/grouped 不应依赖 max-depth 收窄；支持 `-j/--json` |
| `status [path]` | 查看索引状态、统计和兼容性信息 | 项目路径是位置参数，如 `status <project-root>`；`-j/--json` 输出 JSON；`--strict` 检查索引是否已完成、最新，以及应产出符号的语言是否成功解析 | 只读；严格检查失败时退出码为 1。strict 成功不能单独证明索引由当前 extraction version 构建 |
| `cycles [path]` | 列出项目中的循环导入 | 项目路径是位置参数；`-j/--json` 输出 JSON | 只读；发现循环时退出码为 1，不能把非零状态一概当作执行错误 |
| `init [path]` | 初始化 `.codegraph/` 并执行首次建索引 | 项目路径是位置参数；索引默认启用；`-i` 已弃用但为兼容接受；`-f` 允许覆盖疑似 home/文件系统根路径的安全保护；`-y` 跳过提示；`--local-only` 修改索引目录的 `.gitignore` | 创建/写入索引，并可能修改 `.gitignore`；`--yes` 不是用户授权替代 |
| `sync [path]` | 增量同步自上次索引后的文件变化 | 项目路径是位置参数；`-q` 静默输出 | 写入索引；MCP watcher 行为不明确时，不假定自动同步已完成 |
| `index [path]` | 从头扫描并重建完整索引 | 项目路径是位置参数；`-q` 静默；`-v` 输出详细进度；`-f` 允许覆盖 home/文件系统根路径保护，不是重建开关 | 重建/写入索引；目标索引原有内容会被替换 |
| `uninit [path]` | 从项目移除 CodeGraph | 项目路径是位置参数；删除 `.codegraph/`；`-f` 跳过确认 | 删除索引目录；执行前核对目标路径 |
| `unlock [path]` | 移除阻塞索引操作的陈旧锁 | 项目路径是位置参数，如 `unlock <project-root>`；无陈旧锁时返回无需操作 | 仅在发现陈旧锁时移除锁文件；不是索引重建命令 |
| `daemon` / `daemons` | 管理后台 CodeGraph daemon | 无项目路径参数；交互选择要停止的 daemon | 可能停止后台进程；help 未提供非交互目标选择参数 |
| `telemetry [action]` | 查看或设置匿名遥测；action 为 `status`、`on`、`off` | 无项目路径参数；状态查询为 `telemetry status` | 前置顺序和告知规则以主文件为准；`off` 修改偏好并清除未发送缓冲数据 |
| `upgrade [version]` | 检查或安装 CodeGraph 更新；可用版本号指定目标 | `--check` 仅查询是否有更新；`-f` 即使目标版本已安装也重装 | `--check` 发起网络请求；安装/重装会联网并修改 CLI 安装 |
| `install` | 将 CodeGraph MCP server 配置安装到指定 Agent | `-t/--target` 选择 Agent；`-l/--location` 选 global/local；`-i/--init` 还会初始化当前目录；`--print-config <id>` 只打印配置；`--refresh` 重写已有安装 | 通常修改 Agent 配置；`--yes` 会自动使用默认目标/位置；`--init` 另会写当前项目索引 |
| `uninstall` | 从指定 Agent 移除 CodeGraph 配置 | `-t/--target` 选择 Agent；`-l/--location` 选 global/local；`--keep-cli` 保留 CLI | 修改 Agent 配置；执行前核对目标范围 |
| `version` / `--version` | 显示已安装 CodeGraph 版本 | 无项目参数；`version` 命令或全局 `--version` 均可 | 只读 |
| `help [command]` / `--help` | 显示全局或指定子命令帮助 | 子命令名可选 | 只读 |

## 3. 参数形式与行为

- 多数查询命令用 `-p/--path <path>`；`status/init/sync/index/uninit/unlock/cycles` 使用位置参数 `[path]`。`affected` 的项目根用 `-p/--path`，changed files 用位置参数列表或 `--stdin`。以具体子命令 `--help` 为准。
- `-f` 随命令变化：`callers/callees/impact/node/implementations` 是 `--file`，`affected` 是 `--filter`，`context` 是 `--format`；运维命令含义各异。
- `callers/callees --limit` 按 definition 限制关联结果，并限制 JSON union，不是全局 definition 总数。
- `node --file <path>` 才是文件模式；`--offset`、`--limit`、`--symbols-only` 在该模式下使用。
- `files --max-depth` 只适用于 tree；不要指望 flat/grouped 用它限制目录深度。`--no-metadata` 只隐藏文件元数据，不减少文件条目。
- `affected --cross-tier` 会额外沿客户端 HTTP 调用到服务 route、队列 job 到 consumer、event 到 handler 等可识别的进程边界关系遍历。
- 未知 `query --kind` 可静默返回空结果；空结果不能证明符号不存在。

## 4. 状态变更与安全边界

`status`、`telemetry status`、`--help`、`--version`、查询命令及 `install --print-config <id>` 用于读取/打印信息。生命周期命令可能写索引、修改配置、启动/停止进程、联网或删除文件。除主文件遥测前置步骤明示的遥测关闭流程外，执行其他有副作用操作前，说明目标与物理后果并取得用户对该具体操作的决定；`--yes`、`--force` 不是用户授权替代。

| 命令/选项 | 语义 |
|:---|:---|
| `init -f` / `index -f` | 允许在看起来像 home 或文件系统根目录的路径上执行，不是普通重建开关 |
| `index` | 从头重建索引 |
| `uninit -f` | 跳过确认并删除索引目录 |
| `init --local-only` | 使 `.codegraph/` 完全留在 git 外，包含修改其 `.gitignore` |
| `install --print-config <id>` | 打印 MCP 配置片段并退出，不写配置 |
| `upgrade --check` | 检查更新会发出网络请求 |

## 5. 索引状态与版本

`status` 的 up-to-date / strict 成功状态不一定代表索引由当前 extraction engine 构建。检查 JSON 中的 `builtWithVersion`、`currentExtractionVersion`、`reindexRecommended`，或读取文本兼容性提示。MCP 查询也可能提示索引 extraction engine 版本落后而有遗漏风险，并把索引重建留给用户决定。

MCP watcher 的触发条件、自动同步延迟及不同部署中的同步行为未验证，不要把它们写成保证。`sync`、`index`、`init` 都会改变索引状态。
