# -*- coding: utf-8 -*-
"""
scripts/proto.py
原型模式驱动 CLI 入口（实现按职责拆分于 proto/ 包）：
针对在线/本地 HTML 原型的全量探索理解：
  - scan : 全量页面快照（七层 schema：布局树/静态文本/表单/表格/分页器/浮层/图标形状）
  - tap  : 触发交互 + 自动观察（Toast/浮层/路由）+ 可逆自动还原 + 状态变化卡片
  - emit : 汇总生成 proto/ 产物（语义 HTML 还原 + MD 结构册 + JSON 快照 + 状态机 + 批注）

产物定位 = 样式参考（非实现蓝图）：供开发 LLM 按目标项目自身组件库与规范实现相同视觉效果与交互。
原型模式铁律：不截图（非 DOM 渲染 crop 例外）/ 不 wiki / 不 report；CSS 可还原元素禁止截图引用。

用法（一般经 driver.py 分发，也可直接调用）:
  python proto.py init    --session S --browser-path chrome --prefixes URL [--start-url URL]
  python proto.py pages   --session S [--add-current 名称] [--list]
  python proto.py scan    --session S [--page 名称]
  python proto.py tap     --session S --ref N [--action click|fill|hover] [--text X] [--confirm] [--no-revert]
  python proto.py scroll  --session S [--to bottom|top] [--selector css]
  python proto.py exclude --session S --rule "css:.demo-mark" [--source 中途追加]
  python proto.py note    --session S --page 名称 --title 标题 --text 内容
  python proto.py emit    --session S --out ./proto [--project 代号]   # --out 为产物父目录，产物落在 <父目录>/proto/；以 proto 结尾时直接作产物根
  python proto.py status  --session S
"""
import argparse, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import enc_boot  # 字符编码兼容引导（导入即生效）

from proto.scan import cmd_init, cmd_pages, cmd_scan, cmd_scroll, cmd_exclude, cmd_note, cmd_status, cmd_coverage, cmd_resolve, cmd_scope
from proto.traverse import cmd_traverse
from proto.tap import cmd_tap
from proto.emit import cmd_emit
from proto.frontier import cmd_frontier
from proto.branch import cmd_close_branch
from proto.workflow import cmd_flow


def main():
    ap = argparse.ArgumentParser(description="Explore web prototypes and generate proto/ artifacts")
    ap.add_argument("command", choices=["init", "pages", "scan", "tap", "scroll", "exclude", "note", "emit", "status", "coverage", "resolve", "scope", "traverse", "frontier", "branch-close", "flow", "probe-list", "probe-show", "probe-save", "probe-run"])
    ap.add_argument("--session", default="", required=False)
    ap.add_argument("--browser-path", default="edge")
    ap.add_argument("--prefixes", nargs="+")
    ap.add_argument("--start-url")
    ap.add_argument("--tab", default=None)
    ap.add_argument("--page", default=None, help="Registered page name for scan or note")
    ap.add_argument("--diff", action="store_true", help="scan: show observed differences from the previous snapshot, without semantic inference")
    ap.add_argument("--flow-action", choices=["list", "register", "add-step", "update"], default="list", help="flow: ledger operation")
    ap.add_argument("--flow-id", default="", help="flow: stable flow ID")
    ap.add_argument("--step-id", default="", help="flow: stable step ID")
    ap.add_argument("--flow-status", choices=["planned", "in_progress", "verified", "unresolved", "blocked", "not_applicable"], default="planned", help="flow update: step status")
    ap.add_argument("--description", default="", help="flow: step description")
    ap.add_argument("--expected", default="", help="flow: expected observation, not an actual result")
    ap.add_argument("--observed", default="", help="flow update: actual observation; required for verified")
    ap.add_argument("--branch-key", default="", help="flow: outcome branch key, such as accepted, rejected, or unchanged")
    ap.add_argument("--step-source", default="", help="flow: reference to the prototype, requirements, or acceptance criteria")
    ap.add_argument("--evidence", default="", help="flow update: comma-separated evidence references")
    ap.add_argument("--add-current", default=None, help="pages: register the current page under this name after checking scope")
    ap.add_argument("--scope-status", choices=["included", "excluded", "pending", "jump_target"], default=None, help="pages/scope: semantic scope decision")
    ap.add_argument("--scope-reason", default="", help="scope: rationale for inclusion, exclusion, or deferral")
    ap.add_argument("--remove", default=None, help="pages: remove the named page from the session")
    ap.add_argument("--list", action="store_true", help="pages: list registered pages only")
    ap.add_argument("--ref", type=int, help="tap: numeric reference N from scan, corresponding to pN")
    ap.add_argument("--action", choices=["click", "fill", "hover"], default=None)
    ap.add_argument("--text", default="", help="Text for fill or note")
    ap.add_argument("--confirm", action="store_true", help="Compatibility flag; capture confirmation dialogs before clicking the affirmative button by default")
    ap.add_argument("--no-revert", action="store_true", help="tap: leave the opened overlay in place")
    ap.add_argument("--to", default="bottom", help="scroll: bottom|top")
    ap.add_argument("--selector", default=None, help="scroll: optional CSS selector; otherwise use the task's stable ref")
    ap.add_argument("--axis", choices=["x", "y", "both"], default="y", help="scroll: container scroll axis")
    ap.add_argument("--rule", default=None, help="exclude: CSS rule such as css:.demo-mark, or a text pattern")
    ap.add_argument("--source", default="", help="exclude: source of the exclusion rule")
    ap.add_argument("--title", default="", help="note: annotation title")
    ap.add_argument("--out", default="./proto", help="emit: artifact parent directory; a directory named proto is used directly")
    ap.add_argument("--project", default=None, help="emit: project identifier")
    ap.add_argument("--pages", nargs="+", default=None, help="emit: select pages to include")
    ap.add_argument("--name", default="", help="probe-show/save/run: probe name")
    ap.add_argument("--match", default="", help="probe-list/save: pattern the probe applies to")
    ap.add_argument("--desc", default="", help="probe-save: probe description")
    ap.add_argument("--task-id", default="", help="resolve/scroll: exploration task ID; scroll completes only the matching task")
    ap.add_argument("--resolve-status", choices=["completed", "unreachable"], default="unreachable", help="resolve: task resolution status")
    ap.add_argument("--reason", default="", help="resolve: explanatory note; requires --proof-json")
    ap.add_argument("--proof-json", default="", help="resolve: structured ledger-verifiable evidence JSON")
    ap.add_argument("--incomplete-reason", default="", help="Reason for accepting gaps; required with emit --force-incomplete")
    ap.add_argument("--force-incomplete", action="store_true", help="emit: generate a marked incomplete draft; requires --incomplete-reason")
    ap.add_argument("--budget-seconds", type=float, default=600, help="traverse: command time budget in seconds")
    ap.add_argument("--max-rounds", type=int, default=1, help="traverse: maximum structural scan rounds; branch exploration defaults to the frontier workflow")
    ap.add_argument("--auto-tap", action="store_true", help="traverse: explore classified actions, capture results, and leave unknown effects for review")
    ap.add_argument("--auto-branch", action="store_true", help="traverse: revisit branch states in auto-tap mode")
    ap.add_argument("--file", default="", help="probe-save: code file; use this or --text")
    args = ap.parse_args()

    if args.command == "init":
        cmd_init(args)
    elif args.command == "pages":
        cmd_pages(args)
    elif args.command == "scope":
        cmd_scope(args)
    elif args.command == "scan":
        cmd_scan(args)
    elif args.command == "tap":
        if args.ref is None:
            print("ERROR: tap requires --ref N")
            sys.exit(1)
        cmd_tap(args)
    elif args.command == "scroll":
        if args.task_id:
            from proto.state import load_pstate
            task = next((q for q in load_pstate(args.session).get("exploration_queue", [])
                         if q.get("task_id") == args.task_id and q.get("kind") == "scroll" and q.get("status") == "pending"), None)
            if not task:
                print("ERROR: --task-id does not match a pending scroll task")
                sys.exit(1)
            target = task.get("target") or {}
            if not target.get("ref"):
                print("ERROR: The scroll task has no stable ref. Run scan again before executing it.")
                sys.exit(1)
        cmd_scroll(args)
    elif args.command == "exclude":
        cmd_exclude(args)
    elif args.command == "traverse":
        if args.auto_branch and not args.auto_tap:
            args.auto_tap = True
        cmd_traverse(args)
    elif args.command == "frontier":
        cmd_frontier(args)
    elif args.command == "branch-close":
        cmd_close_branch(args)
    elif args.command == "flow":
        cmd_flow(args)
    elif args.command == "note":
        cmd_note(args)
    elif args.command == "emit" and args.force_incomplete:
        if not str(args.incomplete_reason or "").strip():
            print("ERROR: --force-incomplete requires --incomplete-reason")
            sys.exit(1)
        cmd_emit(args)
    elif args.command == "emit":
        cmd_emit(args)
    elif args.command == "status":
        cmd_status(args)
    elif args.command == "coverage":
        cmd_coverage(args)
    elif args.command == "resolve":
        if not args.task_id:
            print("ERROR: resolve requires --task-id")
            sys.exit(1)
        if not args.proof_json:
            print("ERROR: resolve requires --proof-json; --reason alone cannot resolve a task")
            sys.exit(1)
        try:
            args.proof = json.loads(args.proof_json)
        except Exception as exc:
            print(f"ERROR: Invalid JSON in --proof-json: {exc}")
            sys.exit(1)
        cmd_resolve(args)
    elif args.command in ("probe-list", "probe-show", "probe-save", "probe-run"):
        from proto import probes as _probes
        if args.command == "probe-list":
            _probes.cmd_list(args)
        elif args.command == "probe-show":
            if not args.name:
                print("ERROR: probe-show requires --name")
                sys.exit(1)
            _probes.cmd_show(args)
        elif args.command == "probe-save":
            _probes.cmd_save(args)
        elif args.command == "probe-run":
            if not args.name:
                print("ERROR: probe-run requires --name")
                sys.exit(1)
            _probes.cmd_run(args)


if __name__ == "__main__":
    main()
