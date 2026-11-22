# CodeGraph 参数速查

> 适用于 CLI 1.6.4 与 `codegraph_explore` MCP schema。详细工作流程见 `usage-guide.md`；已知参数陷阱见 `pitfalls.md`；项目相关行为边界见 `measurements.md`。

## 0. 查询收窄顺序

目标是先让查询本身精确，再限制定义或输出范围。不同项目的命中数和响应大小差异很大，不使用旧项目的字节数或倍率作为预期值。

| 优先级 | 收窄手段 | 适用情况与作用 | 注意 |
|:---|:---|:---|:---|
| 1 | 精确 query | `explore`、`query`；提供准确符号名、文件名或 route | 泛词会匹配多个定义；文件名通常比泛化描述更容易定位，但实际结果依代码库而变 |
| 2 | 定义/路径限定 | 符号查询用 `-f/--file`；项目边界用 `-p/--path` 或对应命令的位置路径 | `-f` 未匹配时部分符号命令会回退到全部定义，需检查 warning |
| 3 | 分解任务 | 将宽流程拆为入口、单个符号关系、契约和下游实现等子查询 | 比在一次查询中塞入很多泛主题更容易核对结果范围 |
| 4 | 结果列表/图深度 | `--limit`、`--depth`、`--max-nodes` | 每个选项只控制其命令定义的范围；不保证整个响应按比例缩小 |
| 5 | 源码文件数 | MCP `maxFiles` 或 CLI `--max-files` | `maxFiles` 可能改变入选文件集合，输出大小不保证单调变化；不作为首选收窄手段 |

## 1. MCP `codegraph_explore`

| 参数 | 要求 | 说明 |
|:---|:---|:---|
| `query: string` | 必填 | 符号名、文件名、route 或自然语言描述。精确目标优先 |
| `projectPath: string` | 必填 | 目标仓库的绝对路径；根目录或子目录均可向上解析最近的 `.codegraph/`。未索引父目录不会向下查找子项目 |
| `maxFiles?: number` | 可选 | 限制响应中提供源码的文件数。当前 schema 声明默认值按索引规模分档：少于 150 个文件为 4，少于 500 个为 5，其余为 8；以实际挂载 schema 为准 |

每次查询应确认实际挂载的工具名和 schema。工具名可能由宿主包装；调用语法由宿主提供，不要套用某个 SDK 示例。当前 CodeGraph MCP 以 `codegraph_explore` 提供综合探索；若宿主工具清单不同，以实际清单为准。

## 2. CLI 查询参数

下表中的项目路径参数只表示目标仓库；`affected` 的 changed files 是另一组输入，详见该行。

| 命令 | 常用参数及默认值 | 如何使用 |
|:---|:---|:---|
| `explore <query...>` | `-p/--path`、`--max-files` | 查询符号/文件相关源码与调用路径。CLI help 未声明 `--max-files` 默认值；不传时使用程序默认行为 |
| `query <search>` | `-p/--path`、`-l/--limit`（10）、`-k/--kind`、`-j/--json` | 名称搜索。kind 应符合语言和节点类型；未知 kind 可静默返回空 |
| `callers <symbol>` / `callees <symbol>` | `-p/--path`、`-f/--file`、`-l/--limit`（20）、`-j/--json` | 分析上游调用方/下游调用点。limit 按 definition 限制关联结果，JSON union 也受限 |
| `impact <symbol>` | `-p/--path`、`-f/--file`、`-d/--depth`（2）、`-j/--json` | 沿关系分析符号影响范围；文件限定用于区分同名定义 |
| `implementations <symbol>` | `-p/--path`、`-f/--file`、`-d/--depth`（1，范围 1–6）、`-j/--json` | 查找实现/继承指定类型的子类型；depth 1 表示直接实现者 |
| `node <symbol>` | `-p/--path`、`-f/--file` | 查看符号定义与关系；`-f` 在此模式可用于同名符号消歧 |
| `node --file <file>` | `-p/--path`、`--symbols-only`、`--offset`、`--limit` | 文件路径必须跟在 `--file` 后。先看符号映射，再按 1-based 行号分段读取 |
| `context <task...>` | `-p/--path`、`-f/--format`（markdown）、`-n/--max-nodes`、`--no-code` | 组合任务相关节点与关系；format 取 markdown/json；max-nodes 必须是正整数 |
| `files` | `-p/--path`、`--filter`、`--pattern`、`--tests`、`--no-tests`、`--format`（tree）、`--max-depth`、`--no-metadata`、`-j/--json` | 查看索引文件结构。max-depth 只对 tree 生效；no-metadata 只隐藏元数据，不减少文件条目 |
| `affected [files...]` | `-p/--path`、`--stdin`、`-d/--depth`（5）、`-f/--filter`、`-q/--quiet`、`--cross-tier`、`-j/--json` | 项目根用 `-p/--path`；changed files 用位置参数列表或 stdin。filter 定义计作 test 的文件；cross-tier 额外跟踪可识别的跨进程边界 |
| `status [path]` | 位置路径、`-j/--json`、`--strict` | 查看索引状态；strict 检查索引完成、新鲜度和语言解析状态，失败时退出码为 1 |
| `cycles [path]` | 位置路径、`-j/--json` | 列出循环导入；存在循环时退出码为 1 |

大多数查询命令以 `-p/--path <project>` 指定项目；`status`、`cycles` 和索引运维命令以 `[path]` 位置参数指定项目。`affected` 同时有项目路径与 changed-file 输入，不能混为一项。跨命令复用 `-f` 前要核对其长选项含义。

## 3. 索引运维与非查询命令

索引运维命令的项目路径均为位置参数 `[path]`。

| 命令 | 作用及选项 | 注意 |
|:---|:---|:---|
| `init [path]` | 初始化并首次建索引。`-i` 为 deprecated 兼容选项；`-f` 允许覆盖 home/文件系统根保护；`-y` 跳过提示；`--local-only` 调整 `.codegraph/.gitignore` | 创建索引并可能改 `.gitignore` |
| `sync [path]` | 增量同步；`-q` 静默 | 写入索引 |
| `index [path]` | 从头重建；`-q` 静默；`-v` 详细输出；`-f` 是根路径保护覆盖，不是重建开关 | 重建索引 |
| `uninit [path]` | 移除项目索引；`-f` 跳过确认 | 删除 `.codegraph/` |
| `unlock [path]` | 移除阻塞索引的陈旧锁 | 只在发现陈旧锁时删除锁文件；无陈旧锁时无操作 |
| `telemetry [status\|on\|off]` | 查看或设置遥测 | 遵循主文件遥测前置步骤；关闭会清除未发送缓冲 |
| `daemon` / `daemons` | 交互管理后台 daemon | 可能停止所选进程 |
| `upgrade [version]` | 更新 CLI；`--check` 检查更新；`-f` 强制重装 | 检查会联网；安装/重装会修改 CLI |
| `install` | 配置 MCP server；`-t` 目标、`-l` 位置、`-i` 同时索引当前项目、`--refresh` 重写先前安装；`--print-config <id>` 只打印配置 | 通常改 Agent 配置；`-i` 也会写索引 |
| `uninstall` | 移除 Agent 配置；`--keep-cli` 保留 CLI | 修改 Agent 配置 |
| `version` / `--version` | 显示版本 | 只读 |
| `help [command]` / `--help` | 显示帮助 | 只读 |

## 4. 参数共性与注意事项

- **`-f` 不是通用含义**：callers/callees/impact/node/implementations 为 file；affected 为 filter；context 为 format；init/index/uninit 各自另有运维语义。
- **文件限定可能回退**：符号命令的 `-f` 未匹配时可能 warning 并显示全部定义；核对 warning 和目标文件。
- **affected 路径有两组**：`-p/--path` 指项目根，`[files...]`/`--stdin` 指 changed files；`-f/--filter` 是测试 glob。
- **深度和结果数依图结构而异**：`affected --depth` 的 0/负值会得到 0 个测试结果，但不保证遍历节点数为 0；判断漏测时同时查看遍历计数和测试结果。
- **输出规模依内容**：文件数、定义数、图边数和源码长度随项目变化；`--limit`、`maxFiles`、`max-nodes` 只限制各自定义的对象，不保证整体响应同比例缩小。
- **`--json` 不通用**：当前 CLI help 为 query/callers/callees/impact/implementations/affected/files/status/cycles 声明 JSON 选项；explore/node/context 分别使用自然文本、文件模式参数或 `--format json`。
- **`files` 输出视图不同**：`--max-depth` 仅限 tree；flat/grouped 可能输出完整条目，`--no-metadata` 仅隐藏元数据。

## 5. 跨版本核对

使用不同 CLI 版本或不同 MCP schema 时：

1. 先核对版本和当前 `--help`/MCP schema，不根据旧参数表猜测。
2. 区分帮助声明的参数形状/默认值与实际运行行为。
3. 对会写索引、改 Agent 配置、联网、启停进程或删除内容的核对，先说明具体副作用并取得该操作决定。
4. 不同项目规模、代码快照和索引版本产生的结果数量/输出大小不可直接用来归因版本差异；对比须控制相同代码与索引条件。
