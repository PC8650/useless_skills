# CodeGraph 1.6.7 行为与适用边界

> 记录 CLI 1.6.7、当前 MCP `codegraph_explore` schema 与本次实际观察。项目相关数量、输出体积、命中数和关系规模依代码库及索引状态变化，不能视为固定基准。以下区分帮助/schema 声明与实际返回；换版本、schema、宿主或项目后需重新校准。

## 1. 接口与索引

| 项目 | 行为 |
|:---|:---|
| CLI 版本 | `--version` 与 `version` 输出已安装版本；本次为 1.6.7。 |
| CLI 命令 | 全局 help 列出主要命令；完整参数以 `cli-commands.md` 和各命令 help 为准。 |
| MCP schema 与调用记录 | schema 声明 `query`、`projectPath` 必填、`maxFiles:number` 可选；所有已发起请求都显式提供 maxFiles，缺字段默认值未测。4/5/8 是说明中的默认分档，不是本次实测。 |
| MCP 路径/查询边界 | 根/已索引子目录可解析；未索引父目录报无索引且不向下搜索；空 query 报参数错误；全空格 query 返回 no lexical matches 文本。缺少 `projectPath` 请求未发起，必填属性仅为 schema 声明。 |
| MCP maxFiles 数值 | 0/负值可返回结果；0.5 返回 1 个源文件、2.9 返回 2 个。仅这些小数样本表现为向下取整，不外推全域规则。 |
| 索引兼容 | `status --strict` 对旧索引仍可能 exit 0 且提示 rebuild。三仓重建后 builtWithVersion 1.6.7、builtWithExtractionVersion/currentExtractionVersion 30、reindexRecommended false、complete、parse errors 0。 |
| 遥测 | 静态实现中 CLI/MCP 通过各自 process env 与 shared saved config 判断 enabled；MCP tool result 后才记录 usage，disabled 会清 pending、flush/interval 入口先查 status；无 MCP telemetry status API。现有 MCP 离散 PID TCP 采样未见连接，但不证明采样间无短连接或所有出站为零；整机网卡计数变化不能归因 MCP。

update-check 是独立网络路径，缓存路径/TTL/请求 host 见临时静态分析记录；它不是 telemetry。只设遥测关闭不能推断 update-check 不会联网。

## 2. CLI 命令行为

| 命令/参数 | 已实测行为 |
|:---|:---|
| `query --kind/--limit` | 合法 kind class/method 与 1/2 limit 组合返回 JSON；未知 kind 返回空、exit 0；limit 0/-1 空/截断提示、exit 0；非数字 limit datatype mismatch、exit 1 |
| `explore --max-files` | 一个宽 query 设 1/2/8/12/20 观测候选文件 1/2/8/9/15；0 与省略参数表现一致，负数/非数字未报错并可能回更大默认/候选量。数值不是文件返回保证或全局硬上限 |
| `callers/callees --file/--limit/--json` | file 匹配收窄，未匹配 warning 后回退；limit 0 仍有 definitions，负数扩大结果，坏值静默回默认。按每 definition/JSON union 观察 |
| `impact --file/--depth/--json` | 正深度 1/2/4 回显；0/-1 回显 1；坏字符串 JSON `depth:null`、exit 0 |
| `implementations --file/--depth/--json` | file 不匹配回退；depth 0/7 夹到 1/6，坏值回直接层级 |
| `context --max-nodes/--format/--no-code` | 正整数+no-code+JSON 组合返结构；max-nodes 0/负数、未知 format、`--json` 报错 exit 1 |
| `node --file/--offset/--limit` | offset 0/负数/非数字从开头读；limit 0/负数不限制长度；越界 offset 提示但 exit 0；符号模式选项不改模式 |
| `files --filter/--pattern/--tests/--no-tests/--format/--max-depth/--no-metadata/--json` | tree 才受 max-depth；filter/pattern 可组合；无测试时 `--tests --json` 为文本 not found 而非 JSON；`--tests --no-tests` 与 no-tests 相同；未知 format 退回 tree 且 exit 0 |
| `affected --files/--stdin/--depth/--filter/--cross-tier/--quiet/--json` | 位置文件与 stdin 可并列；changedFiles 可含两组输入；quiet 单独 stdout 空/exit 0，quiet+json 返回 JSON；depth 0/-1/bad 的单一样本都返回同一结构/exit 0，未建立普遍语义 |
| `status --json/--strict` | `--strict --json <path>` 返回 JSON/exit 0；status 不接受 `--path`；缺路径默认当前目录，可返回 initialized=false/exit 0。三仓重建后 complete/版本匹配/pending 0 |
| `cycles --json` | 一个仓返回 count=0/empty cycles/exit 0；未索引当前目录报 not initialized/exit 1 |
| CLI `telemetry` | off 成功提示缓冲删除，随后 status disabled；MCP 服务恢复不是遥测停止的直接测量 |
| 生命周期命令 | index 在授权后实际重建三仓；其余 help 已查，未完整实跑，见第 4 节 |

### 规模与截断观测

| 命令 | 实测规模观察 | 边界 |
|:---|:---|:---|
| `files` | CLI 无范围 JSON 返回 6,811 个文件记录、stdout 约 1,577,457 字符；限定子树 JSON 返回 96 个文件记录、约 20,790 字符 | 记录数和字符长度是 CLI 命令输出观测，不是 GUI/MCP 展示字节上限 |
| `explore` | 候选源码块随 query 与 `--max-files` 变化；同一 query 的字符数非单调，高值可因候选数有限而达不到设置值 | 不是全局硬上限证据 |
| `callers` | 多 definitions 中 per-definition limit 和 union 共同影响结构与体积 | 应检查每 definition 的 caller 数和 warning |
| MCP `maxFiles` | 0/负值被接受，小数 0.5/2.9 返回 1/2 个源码文件的样本；候选数可少于参数。宽 query maxFiles=25 只显示 9 文件并见 tool truncated output 警告 | 不推断服务端找到总量/字节硬上限；默认值缺字段请求未发起 |

### 尚未测出的边界

没有对每条命令参数做全笛卡尔积穷举；未确定 CLI/MCP 硬输入数量/响应字节上限、所有最大 depth/语言/图结构、所有非法 JSON/schema 类型、并行与取消、CLI/宿主每层截断上限、MCP 默认 maxFiles。所有结论仅适用于此版本、当前 schema/调用通道和已测项目。

## 3. 版本比较边界

项目规模、内容、索引配置或 extraction version 不同，都会改变命中数、图关系、排序、输出体积和性能。若要把行为差异归因于 CodeGraph 版本，需使用相同代码快照、索引配置、查询与参数，并记录索引构建版本及 extraction version。条件不一致时分别描述观察，不推断版本因果。

## 4. 未执行的有副作用命令

- `daemon` 可能停止后台进程；只核对 help，未选择/停止 daemon，也未测其交互/取消路径。
- `install`/`uninstall` 会更改运行环境配置；未执行任何写配置操作。`install --print-config` 只打印配置但未实测。
- `telemetry on` 会改变用户偏好，未执行。
- `upgrade`/`upgrade --check` 可能联网；未运行，也未验证代理/网络故障返回。
- `init`、`sync`、`uninit` 未做独立实测；`index` 对三个索引执行过重建，但未遍历其全部 flags、取消或失败路径。
- `unlock` 在活动 writer lock 下受阻；未删除活动锁，也未测试真正陈旧锁的删除路径。活动 writer 不能误当 stale lock。
- HTTP route 实际 endpoint 未发业务请求；只读代码图结果不验证 HTTP status、鉴权、中间件或真实 response body。

## 5. CLI/MCP 命令与参数覆盖矩阵

| 接口/命令族 | 已实测 | 未覆盖/须保留边界 |
|:---|:---|:---|
| MCP `codegraph_explore` | query/path 根与子目录、空/空白 query、未索引父目录、maxFiles 0/1/2/3/8/12/25、负数、小数 0.5/2.9、宽/窄 query、不同仓库返回、工具层截断警告 | 非数字/字符串/null maxFiles 未通过 schema；省略字段请求未发起；服务端硬字节/候选上限与完整响应边界未测 |
| CLI `status/version/help` | version、主要 help、三仓 status JSON+strict | 损坏索引、进程竞争、帮助版本差异等未穷举 |
| CLI `query/explore/context` | 合法组合、0/负数/坏字符串的多类行为、JSON格式组合、候选/字符样本 | 所有参数交叉组合、超大值/小数、CLI/宿主不同输出上限未穷举 |
| CLI `callers/callees/impact/implementations/node` | file match/fallback、limit/depth/offset/line range、JSON 与多个非法值 | 所有语言、全部 overload/fan-out、每种混合参数排列未穷举 |
| CLI `files/affected/cycles` | format/filter/pattern/depth/JSON/quiet/stdin/位置文件多个组合；一次 cycles JSON | glob 全语法/冲突 flags、多仓 cycles 边界、宿主极大输出上限未测 |
| 生命周期命令 | index 写索引在单独授权后执行 | init/sync/uninit/stale unlock/daemon/install/uninstall/upgrade/check/on/取消与失败分支未完整实跑；说明见第 4 节 |

本表是当前版本、当前工具界面和已指定项目的测试范围，不表示整个 API 参数空间已被穷举。
