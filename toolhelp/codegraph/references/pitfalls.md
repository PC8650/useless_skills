# CodeGraph 参数注意事项（P1–P12）

> 适用于 CodeGraph CLI 1.6.7。参数说明以命令帮助为准；项目相关结果数量和体积取决于目标代码库与索引状态。

## 症状索引

| 症状 | 条目 |
|:---|:---|
| kind/符号查不到 | P1 |
| 短选项含义不符 | P2 |
| limit 后结果仍多 | P3 |
| 加 `-f` 后结果变多 | P4 |
| affected 漏报/返回源文件 | P5、P6 |
| maxFiles 调小但输出变大 | P7 |
| files 输出过大/深度不生效 | P8、P9 |
| node 选项似乎不生效 | P10、P11 |
| project path 参数形式不符 | P12 |

## P1 · `query --kind` 空结果不等于参数验证

- **影响参数**：`query --kind`。
- help 将 kind 描述为节点类型，但不列出完整枚举。合法 kind 与 `--limit` 组合返回相应 JSON；未知 kind 可返回空数组且退出码 0，不能视为严格输入校验。
- 已实测 `--limit 0` 和 `--limit -1` 返回空/截断提示且 exit 0；非数字 limit 报 datatype mismatch、exit 1。
- 空数组/零结果可能来自 kind、符号名、索引或参数，必须改变一个变量逐项排查。

## P2 · `-f` 含义因命令而异

| 命令 | `-f` 含义 |
|:---|:---|
| `callers` / `callees` / `impact` / `node` / `implementations` | `--file` |
| `affected` | `--filter` glob |
| `context` | `--format` |
| `init` / `index` / `uninit` | 各自的运维语义 |

跨命令复用参数前先查看对应 `--help`。

## P3 · `callers/callees --limit` 不是定义总数限制

- **`callers/callees --limit` 不限制定义总数。** help 描述每个 definition 的关联数量；实测 0 仍返回定义结构，-1 反而产生远大于 0 的输出；非数字值可能静默回到默认量。`impact --depth` 的 0/-1 回显 1，坏字符串回显 `null` 且 exit 0。只使用合法正值，并检查 JSON 的 depth/definition/关联数量。

## P4 · 文件限定符未命中可能展示全部定义

已实测 callers、callees、implementations 的未匹配 `--file` 会 warning 并回退到全部定义；impact 的帮助也声明此行为，但本次未单独实测 impact miss。结果变多可能是回退，不是查询更准确。必须检查 warning、定义路径和符号重载数量。

## P5 · `affected --filter` 的匹配行为

help 将 filter 描述为筛选测试文件。已测的一个 query 中，glob 命中 changed file 本身时该源文件被列为 `affectedTests`，`totalDependentsTraversed=0`；该组合有实际异常风险。位置文件与 stdin 可同时产生多条 `changedFiles`。不要将该单样本推断为所有 glob/path 都如此；分别核对 `changedFiles`、`affectedTests` 和 traversed。

## P6 · `affected --depth` 影响遍历范围

help 默认 depth 为 5。当前样本里 0、-1 与非数字 depth 均未报错，返回结构显示 0 个 `affectedTests`、`totalDependentsTraversed=0`；这只是一个 source-file 查询观察，不能据此断言全图行为。合法深度应比较多个值并核对路径；invalid depth 标为未定义/未确认。

## P7 · `maxFiles` 不是返回文件数保证，也无单调字节关系

MCP schema 说明默认档位 4/5/8，但本次请求记录均显式提供 `maxFiles`；省略默认值未测。整数 0/1/2/3/8/12/25、负值和小数 0.5/2.9 已有实际请求。候选数受 query 影响、可能低于参数；宽 query maxFiles=25 的展示层出现截断警告，因此不能推断服务端总候选数或硬上限。非数字/字符串/null 不符合 MCP schema number 类型，本次未提交，不能推断服务端错误行为。CLI 与 MCP 必须分开校准。

## P8 · 无范围 `files` 可能产生大量输出

输出量取决于 project/filter/pattern。一个大型索引无范围 JSON 实测 6,811 个文件记录、约 1.58M stdout 字符；限定子树 JSON 为 96 条、约 20.8K 字符。工具层/聊天层仍可能截断；CLI exit 0 不证明最终呈现完整。宽列表优先收窄范围并记录记录数、字节/字符、stdout/stderr、截断标记。

## P9 · `files --max-depth` 只适用于 tree

help 将 max-depth 限定为 tree。flat/grouped/package 不应依赖 max-depth 做深度收窄，但 filter/pattern 仍有效。无效 format 在已测调用中退回默认 tree 且 exit 0；先看输出头和 record 数确认实际 view。

## P10 · `node` 的范围选项仅供文件模式

help 将 `--offset`、`--limit`、`--symbols-only` 定义为文件模式选项。符号模式组合这些参数不会转成文件模式。文件模式中 offset 0、负数和非数字均观察为从开头读取；limit 0/负数取消行数限制；越界 offset 仅返回提示且 exit 0。始终用合法的正 offset/limit 并核对首末行。

## P11 · `node --file` 路径必须作为选项值

正确形式：`node --file <path> --symbols-only`。路径必须作为 `--file` 的值；文件模式配 `--offset N --limit M`。路径或数值类型错误可能静默回退到文件开头或全文件，需验证返回行范围而不是只检查退出码。

## P12 · 项目路径传参形式不统一

| 命令族 | 路径形式 |
|:---|:---|
| `explore` / `callers` / `callees` / `impact` / `query` / `node` / `context` / `files` / `affected` / `implementations` | `-p, --path <path>` |
| `status` / `cycles` / `init` / `sync` / `index` / `uninit` / `unlock` | 位置参数 `[path]` |
| `affected` | 项目路径用 `-p/--path`；changed files 用位置参数列表或 `--stdin` |

跨命令复制路径选项前查看对应命令帮助。
