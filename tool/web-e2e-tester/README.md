# Web E2E Tester

用于两类 Web 工作：验证业务预期，或整理 HTML 原型的页面结构与可观察交互。入口是 `scripts/driver.py`。测试模式与原型模式共用浏览器连接和白名单检查，但记录方式、流程和产物不同。

## 环境依赖

- Python 3.8 或更高版本。
- 第三方 Python 包：Playwright。运行 `python scripts/check_env.py` 检查环境；如果缺少依赖，不要自行安装，先告知用户并取得授权。
- 运行浏览器命令还需要一份本机 Edge 或 Chrome 可执行文件，或用户指定的兼容浏览器路径。浏览器由 driver 连接，不由此 skill 下载或安装。
- 只运行离线单元测试时不需要启动浏览器。浏览器测试需显式设置 `WEB_E2E_BROWSER_PATH` 才会启用。
- Python/CLI 核心代码使用跨平台接口，并已在 Windows 上验证。macOS/Linux 上可能可以连接浏览器，但进程清理和完整浏览器流程尚未验证；不保证跨平台行为等价。

## 模式

| 模式 | 用途 | 主要产物 |
| --- | --- | --- |
| 测试模式 | 按步骤执行测试目标并记录观察、校验和证据 | `<emit 父目录>/report/` |
| 原型模式 | 在明确范围内扫描页面，并探索可观察的交互状态 | `<emit 父目录>/proto/` |

根据任务选择一种模式，不混用产物流程。完整操作规约见 [`SKILL.md`](SKILL.md)、[`references/test-mode.md`](references/test-mode.md) 和 [`references/proto-mode.md`](references/proto-mode.md)。

**首次使用建议**：首次使用时，可从一个最小且可验证的业务闭环开始测试，并由人员适时介入，协助 LLM 完成一次测试模式流程。测试过程中，可将已确认的系统基础技术框架和组件知识沉淀至本 skill 的 Wiki，供后续任务查阅，减少正式测试中的重复摸索。

## 提示词模板

模板中的 `{{...}}` 是待填写内容，不是默认事实。按实际情况填写；不适用的可选部分可以删除。不要在模板或日志中放真实密码、token 或验证码。

### Test：Web E2E 测试

```text
【任务类型】Web E2E 测试（web-e2e-tester · 测试模式）

◆ 绑定（必填）
- 白名单：{{协议+主机}}（端口规则：未写=不限，写=精确匹配）
- 起始页：{{url}}
- 浏览器：{{edge | chrome | 可执行文件路径}}
- 项目代号：{{wiki 命名空间}}

◆ 鉴权（系统无登录则删除本段）
- 方式：{{账密 | 扫码+切换口径 | token 注入}}
- 后置交互：{{登录成功后必经的选择类弹窗/引导及选择口径}}
- 动态凭据：{{验证码来源或免验口径}}

◆ 数据前置（无依赖则删除）
- 前置状态：{{须已存在的数据/账号权限/初始状态}}
- 影响禁区：{{不允许触碰的数据范围}}

◆ 目标
{{一句话：什么业务动作 + 什么前置下 + 达到什么可观察结果}}

◆ 步骤（一步一动作一预期，按序编号）
N. 动作{{…}} → 预期{{…}} → 证据口径{{…}}
硬约束另列：{{人员/数量/方式/范围类必须满足项，须可枚举可核对}}

◆ 产物
- 输出：{{emit 父目录}}
```

### Proto：HTML 原型结构化理解

```text
【任务类型】HTML 原型结构化理解（web-e2e-tester · 原型模式）

◆ 绑定（必填）
- 白名单：{{协议+主机 或 本地目录口径}}
- 起始页：{{url 或本地文件}}
- 浏览器：{{edge | chrome | 路径}}

◆ 产物
- 输出：{{emit 父目录}}
- 定位声明：样式参考非实现蓝图（默认由 README 承载）

◆ 范围与排除
- 排除：{{可判定规则：选择器/元素名/区域}}（来源：{{起始口径 | 中途追加}}）
- 范围裁决主体：{{我点名 | 按导航语义推断并逐项登记}}；未决目标一律 pending 等我裁决
- 预算：{{budget-seconds}} / {{max-rounds}}
```

## 产物

测试报告目录由 `report.py` 生成：

```text
report/
├── README.md
├── html/report.html
├── llm/
│   ├── test_audit.json
│   ├── bug_report.json
│   └── bug_report.md
├── res/          # 截图、元素清单及较长的接口证据
├── attach/       # 用户提供并指定归档的测试输入（可选）
└── downloads/    # 符合归档条件的已完成下载（可选）
```

先读 `report/README.md`，再用 `llm/test_audit.json` 按 `gid`、`seq` 和证据路径核验记录。失败目标是测试结果，不等同于已定位根因。截图用于人工审计，不单独证明业务通过。

原型目录由 `proto emit` 生成：

```text
proto/
├── README.md
├── index.html
├── pages/<page>.html
├── data/
│   ├── <page>.md
│   ├── <page>.snapshot.json
│   ├── state-machine.json
│   ├── coverage.json
│   └── critical-flows.json
├── annotations/<page>.md
└── assets/
```

推荐先读 `proto/README.md` 和页面结构册，再结合完整 snapshot、状态机与 coverage 核对。未观察到某行为，不等于该行为不存在；原型值也不一定是真实业务数据或接口契约。

## 设计取舍与边界

- `driver.py` 是统一命令入口，便于统一处理 session 和白名单；代价是命令应逐条串行执行。命令超时或结果不明时，不自动重试同一 session。
- 白名单用于 driver 的页面访问与证据检查，**不是网络防火墙**，也不阻止浏览器页面自身发出的请求。
- 原型扫描依赖当前可观察的 DOM、ARIA、几何信息和有限预算。闭合 Shadow DOM、跨域 frame、canvas 内部结构及服务端状态不一定可见；不能据此承诺穷尽任意 Web 实现。
- 原型 `ref` 是状态内定位句柄，不是业务对象的永久 ID。ARIA 状态作为观察数据；新 session 与旧 session 使用不同 ref identity 规则以兼顾解耦和旧状态兼容。
- 输出路径、浏览器进程回收和平台行为应以实际环境验证为准；脚本可运行不代表所有平台的进程清理均已验证。

## Skill 目录

```text
web-e2e-tester/
├── README.md                  # 本文件
├── SKILL.md                   # 模式选择与共用规约
├── references/                # test/proto、命令、报告、Wiki 等说明
├── scripts/
│   ├── driver.py              # 统一 CLI 入口
│   ├── dcore/                 # 测试模式的浏览器、会话、操作和证据实现
│   ├── proto.py               # 原型模式 CLI 入口
│   ├── proto/                 # scan、tap、traverse、state、emit 等实现
│   ├── report.py              # 测试报告生成器
│   ├── session_guard.py       # session 与白名单守卫
│   ├── wiki.py                # Wiki 命令与持久化写入门禁
│   └── wiki_review.py         # Wiki 审阅摘要、正文读取与收据校验
├── tests/                     # 单元测试；浏览器 fixture 为 opt-in
├── codegraph.json             # CodeGraph 排除配置
└── wiki/                      # 运行期知识卡片与索引数据
```

`codegraph.json` 将生成的 `wiki/**` 排除在源码索引之外。详细命令以 [`references/commands.md`](references/commands.md) 为准；报告与原型产物规范分别见 [`references/report-spec.md`](references/report-spec.md) 和 [`references/proto-spec.md`](references/proto-spec.md)。
