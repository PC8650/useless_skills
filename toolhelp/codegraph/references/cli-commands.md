# CodeGraph CLI 命令与运维参考

> 适用 CLI 1.6.7。参数以执行环境的 `codegraph <command> --help` 为准。查询结果数量与体积依项目内容和索引状态变化，不应把某个项目上的结果规模当成固定值。

## 1. 定位 CLI 与首次使用

按以下顺序定位 CodeGraph CLI，并将结果记作 `$CG`。MCP/CLI 共用的遥测前置流程以主文件 [SKILL.md](../SKILL.md) 的「遥测前置步骤」为唯一规则来源；关闭遥测会修改偏好并清除已缓冲、尚未发送的数据。

1. 检查运行环境提供的专用 CLI 路径设置；若设置且指向可执行入口，优先使用。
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
| `implementations <symbol>` | 查找子类型实现/继承关系 | `-p/--path`；`-f/--file`；`-d/--depth` help 声明 1–6；`-j/--json` | 已测 0/7 被夹到 1/6，坏字符串回直接层级；超范围不要依赖静默修正 |
| `affected [files...]` | 根据一个或多个 changed source files 查找受影响的测试文件 | 项目根用 `-p/--path`；changed files 用位置参数列表或 `--stdin`（每行一个路径）；`-d/--depth` 默认 5，限制依赖遍历层数；`-f/--filter <glob>` 定义哪些文件计作 test；`-q` 仅输出路径；`--cross-tier` 额外跨 HTTP route、队列 consumer、event handler 等边界跟踪 | 只读；`--filter` 不是项目路径参数。glob 命中 changed file 本身时可能把它作为 affected test 返回并短路依赖遍历；JSON 的 `affectedTests` 和 `totalDependentsTraversed` 用于识别该情形。depth 改变可达范围；零测试结果不代表没有依赖节点。
| `files` | 从索引列出项目文件结构 | `-p/--path`；`--filter`、`--pattern`、`--tests`、`--no-tests`；`--format tree|flat|grouped|package`；`--max-depth`；`--no-metadata`；`-j/--json` | 无效 format 实测退回默认 tree；`--tests` 无结果时可返回文本消息而非 JSON；无范围输出可能超 million chars，先收窄路径 |
| `status [path]` | 查看索引状态、统计和兼容性信息 | 项目路径是位置参数，如 `status <project-root>`；`-j/--json` 输出 JSON；`--strict` 检查索引是否已完成、最新，以及应产出符号的语言是否成功解析 | 只读；严格检查失败时退出码为 1。strict 成功不能单独证明索引由当前 extraction version 构建 |
| `cycles [path]` | 列出项目中的循环导入 | 项目路径是位置参数；`-j/--json` 输出 JSON | 只读；发现循环时退出码为 1，不能把非零状态一概当作执行错误 |
| `init [path]` | 初始化 `.codegraph/` 并执行首次建索引 | 项目路径是位置参数；索引默认启用；`-i` 已弃用但为兼容接受；`-f` 允许覆盖疑似 home/文件系统根路径的安全保护；`-y` 跳过提示；`--local-only` 修改索引目录的 `.gitignore` | 创建/写入索引，并可能修改 `.gitignore`；`--yes` 不是用户授权替代 |
| `sync [path]` | 增量同步自上次索引后的文件变化 | 项目路径是位置参数；`-q` 静默输出 | 写入索引；MCP watcher 行为不明确时，不假定自动同步已完成 |
| `index [path]` | 从头扫描并重建完整索引 | 项目路径是位置参数；`-q` 静默；`-v` 输出详细进度；`-f` 允许覆盖 home/文件系统根路径保护，不是重建开关 | 重建/写入索引；目标索引原有内容会被替换 |
| `uninit [path]` | 从项目移除 CodeGraph | 项目路径是位置参数；删除 `.codegraph/`；`-f` 跳过确认 | 删除索引目录；执行前核对目标路径 |
| `unlock [path]` | 移除阻塞索引操作的陈旧锁 | 项目路径是位置参数，如 `unlock <project-root>`；无陈旧锁时返回无需操作 | 仅在发现陈旧锁时移除锁文件；不是索引重建命令 |
| `daemon` / `daemons` | 管理后台 CodeGraph daemon | 无项目路径参数；交互选择要停止的 daemon | 可能停止后台进程；help 未提供非交互目标选择参数 |
| `telemetry [action]` | 查看或设置匿名遥测；action 为 `status`、`on`、`off` | 按主文件“遥测前置步骤”执行。MCP 配置使用 `"CODEGRAPH_TELEMETRY": "0"`，修改后必须停止旧进程并重启该服务 |
| `upgrade [version]` | 检查或安装 CodeGraph 更新；可用版本号指定目标 | `--check` 仅查询是否有更新；`-f` 即使目标版本已安装也重装 | `--check` 发起网络请求；安装/重装会联网并修改 CLI 安装 |
| `install` | 将 CodeGraph MCP 配置接入运行环境 | `-t/--target` 选择目标；`-l/--location` 选择配置位置；`-i/--init` 还会初始化当前项目；`--print-config <id>` 只打印配置；`--refresh` 重写已有配置 | 通常修改运行环境配置；`--yes` 会自动采用默认目标/位置；`--init` 另会写当前项目索引 |
| `uninstall` | 从运行环境移除 CodeGraph 配置 | `-t/--target` 选择目标；`-l/--location` 选择位置；`--keep-cli` 保留 CLI | 修改运行环境配置；执行前核对目标范围 |
| `version` / `--version` | 显示已安装 CodeGraph 版本 | 无项目参数；`version` 命令或全局 `--version` 均可 | 只读 |
| `help [command]` / `--help` | 显示全局或指定子命令帮助 | 子命令名可选 | 只读 |

## 3. 参数形式与行为

### 已实测的组合与边界

| 命令组合/参数 | 实际观察 | 处置提示 |
|:---|:---|:---|
| `query -k class -l 1 -j` / 长参数等价组合 | 返回 JSON 数组；合法 kind 与 limit 组合有效 | 检查数组长度，不只看退出码 |
| `query --kind <未知>` | 空数组、退出 0 | 不能据此断言符号不存在或 kind 被严格校验 |
| `query --limit 0` / `-1` | 空结果/截断提示，退出 0 | 退出成功不代表结果完整 |
| `query --limit <非数字>` | datatype mismatch，退出 1 | 需记录 stderr 与退出码 |
| `explore --max-files 0` | 与省略参数表现一致 | CLI 行为不代表 MCP 行为 |
| `explore --max-files <负数>` | 未报错；对该查询返回默认/候选规模 | 不能当成 0 或合法限制 |
| `explore --max-files <非数字>` | 未报错，输出可能比合法的小值更大 | 参数解析未严格报错，使用非数字值不可依赖 |
| `explore --max-files 1/2/8/12/20` | 同一 query 观察 1/2/8/9/15 源文件；候选不足可少于参数值；高值不是全局硬上限 |
| `context --max-nodes 1 --no-code --format json` | JSON 返回结构仍有 query/summary/entryPoints 等字段；节点数限制适用 | `--format json` 是格式选项 |
| `context --max-nodes 0` / 负数 | 报错，退出 1 | 只接受正整数 |
| `context --format <未知>`、`context --json` | 报错，退出 1 | `context` 不支持 `--json` 别名 |
| `callers/callees --file <匹配/不匹配> --limit N --json` | 匹配文件会收窄定义；不匹配会 warning 后回退全部定义；多定义可能使整体结果仍多 | 必须审阅 warning/定义数量 |
| `callers --limit 0/-1/<非数字>` | 0 仍返回定义结构；负数结果远大于合法小值；非数字不报错并回退默认规模，均可能退出 0 | 不把非零/错误输入当强约束 |
| `impact --depth 0/-1/<非数字> --json` | 0/-1 返回 depth=1；非法数字返回 JSON depth=null；仍退出 0 | depth 必须用合法正整数并核对响应 depth |
| `implementations --depth 0/7/<非数字>` | 0 夹到 1；7 夹到 6；非数字未报错、回到直接层级 | help 声明 1–6；不要依赖越界值 |
| `node --file --offset 0/-1/<非数字> --limit N` | offset 0/-1/非数字均从文件开头返回；越界 offset 提示并退出 0 | 核对首行/行号，不只看退出码 |
| `node --file --limit 0/-1` | 0/-1 会返回不受限文件内容 | 大文件先设正数 limit |
| `files --filter/--pattern --format tree --max-depth N --json` | 组合返回 JSON 列表/有限目录；`--no-metadata` 不改变记录数 | `--filter`、`--pattern` 可组合收窄 |
| `files --format flat/grouped/package --max-depth N` | `max-depth` 不构成这些视图的可靠深度上限；flat/grouped 对同一限定目录返回相同记录数 | 使用 filter/pattern 直接收窄 |
| `files --format <未知>` | 未知 format 退回默认 tree，退出 0；若未加过滤会返回整个仓库的大量结果 | 先限定范围；不要把退出 0 当 format 生效 |
| `files --tests --no-tests` | 两个互相冲突的过滤同时给出时仍有结果，未报错 | 不组合相互冲突的 test filters |
| `affected <files...> --stdin --depth --filter --cross-tier --json` | 位置文件与 stdin 可合并；输出 `changedFiles` 保留两来源，JSON 有 `affectedTests`、`totalDependentsTraversed` | 验证 changedFiles 是否与实际输入一致 |
| `affected --quiet --json` | JSON 优先表现，quiet 未移除 JSON 结构 | 组合 flag 的实际输出要看结果而非 help 文案 |
| `affected --depth <非数字>` | 未报错并返回正常结构，exit 0；实际 depth 语义未从该调用确认 | 只用合法深度，并核对遍历字段 |

### 尚未覆盖的参数/组合

尚未逐项穷举每个命令的所有非法类型、数值边界、重复 flag、位置参数重排和组合排列；也未对每种语言/index 大小验证输出体积上限。每个新增 CLI 版本都应对照 `--help` 重跑关键合法组合、最小/最大值、负值、0、非数字、路径/文件匹配与 JSON 结构。`--yes`、`--force` 不替代操作授权。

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

`status` 的 up-to-date / strict 成功不保证 extraction version 匹配；同时核对构建版本、当前 extraction、重建建议、complete 状态与 parse errors。活动 writer lock 不得当作 stale lock 删除；重建前按运行环境机制处理活动 writer。MCP watcher 触发/延迟未验证，不写成保证。

本文件用于命令目录、参数位置及操作副作用分类；每项行为实测的参数组合、响应字段、返回规模与缺口以 `measurements.md` 为准。

