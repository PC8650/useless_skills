# CodeGraph 参数注意事项（P1–P12）

> 适用于 CodeGraph CLI 1.6.4。参数说明以命令帮助为准；项目相关结果数量和体积取决于目标代码库与索引状态。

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
- help 将 kind 描述为节点类型，但不列出完整枚举。未知 kind 可返回空结果而不报错；Java 查询中 `bogus`、`func`、`function` 都返回空，`method` 能命中方法。
- 按目标语言和目标节点的实际 kind 查询。空结果不能单独证明符号不存在或 kind 有效。

## P2 · `-f` 含义因命令而异

| 命令 | `-f` 含义 |
|:---|:---|
| `callers` / `callees` / `impact` / `node` / `implementations` | `--file` |
| `affected` | `--filter` glob |
| `context` | `--format` |
| `init` / `index` / `uninit` | 各自的运维语义 |

跨命令复用参数前先查看对应 `--help`。

## P3 · `callers/callees --limit` 不是定义总数限制

help 将 `--limit` 定义为每个 definition 的最大关联结果数，并注明 JSON union 也受限制。多 definition 查询中，调整 limit 不会移除定义，只限制每个定义的关联列表。实际返回体积取决于定义数量和关联关系数量。

## P4 · 文件限定符未命中可能展示全部定义

`callers/callees/impact/implementations` 的 help 说明 `-f` 无匹配时会显示全部定义并附说明；callers 查询验证了该行为且输出 warning。检查文件路径或后缀确实匹配，再解释结果数量。

## P5 · `affected --filter` 的匹配行为

help 将 filter 描述为用于筛选“counts as tests”的文件。glob 命中 changed file 本身时，该文件会出现在 `affectedTests` 中，且 `totalDependentsTraversed` 为 0。使用具体测试 glob，并检查 JSON 的 `changedFiles`、`affectedTests`、`totalDependentsTraversed`，不将 changed file 本身误当成测试结果。

## P6 · `affected --depth` 影响遍历范围

help 默认 depth 为 5，定义为最大依赖遍历深度。0 和负数会得到 0 个测试结果，但不保证依赖遍历节点数为 0；正整数增加可达遍历范围。测试文件命中数取决于项目结构，默认深度是否漏报不能脱离目标代码库判断。疑似漏报时用多个正整数深度比较，并核对依赖路径。

## P7 · `maxFiles` 不能保证输出体积单调

MCP schema 默认按索引规模分档：少于 150 个文件为 4，少于 500 个为 5，其余为 8；CLI help 未声明默认值，传 0 在已验证查询中等同省略参数。宽查询的输出大小可能随参数值非单调变化；精确单文件查询不能确认截断边界或固定硬上限。不同代码库、源码长度和工具输出结构都会影响结果。先精确化 query，再把 `maxFiles` 作为辅助限制。

## P8 · 无范围 `files` 可能产生大量输出

输出文件数和体积依赖项目规模。限制结构时使用默认 tree 格式加 `--max-depth N`，或指定 `--filter`/`--pattern`；不要在大型项目中无范围枚举。

## P9 · `files --max-depth` 只适用于 tree

help 将 max-depth 限定为 tree 格式。flat/grouped 不应依赖 max-depth 做目录深度限制。需要深度收窄时使用 tree。

## P10 · `node` 的范围选项仅供文件模式

help 将 `--offset`、`--limit`、`--symbols-only` 定义为文件模式选项。查看文件区段时使用 `node --file <path>`，再加所需选项。

## P11 · `node --file` 路径必须作为选项值

正确形式：`node --file <path> --symbols-only`。不要把文件路径作为位置参数后又省略 `--file` 的值。分段形式为 `node --file <path> --offset N --limit M`。

## P12 · 项目路径传参形式不统一

| 命令族 | 路径形式 |
|:---|:---|
| `explore` / `callers` / `callees` / `impact` / `query` / `node` / `context` / `files` / `affected` / `implementations` | `-p, --path <path>` |
| `status` / `cycles` / `init` / `sync` / `index` / `uninit` / `unlock` | 位置参数 `[path]` |
| `affected` | 项目路径用 `-p/--path`；changed files 用位置参数列表或 `--stdin` |

跨命令复制路径选项前查看对应命令帮助。
