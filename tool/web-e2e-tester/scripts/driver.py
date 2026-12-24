# -*- coding: utf-8 -*-
"""
scripts/driver.py
Web 全链路测试驱动 CLI 入口（实现按职责拆分于 dcore/ 包）：
支持 Windows 原生/便携浏览器、动态端口与 Session、多前缀过滤合并、程序级 Tab 虚拟句柄与 CSS 量化检测。
"""
import argparse, json, os, sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Windows 控制台/管道输出统一 UTF-8，避免中文乱码（GBK 控制台下重定向输出时生效）
# 字符编码兼容引导（导入即生效：三流 UTF-8 / 子进程环境注入 / 控制台 65001 显示兼容）
import enc_boot

from dcore.session import add_goal, append_step, query_captured_apis, get_current_goal, get_session_meta_file, load_goals, load_state, patch_step, save_goals, save_state
from dcore.capture import drain_api_log, drain_cdp_network, inject_api_hook
from dcore.nav import resolve_nav, set_nav
from dcore.interact import capture_shot_dedup
from dcore.browser import add_prefix, check_page_whitelist, generate_random_session_id, init_session, list_tabs, resolve_target_page
from dcore.ops import check_style, crop_element, do_action, dump_ui, run_js
from dcore.lifecycle import cleanup_residue, close_session
from session_guard import guarded_session, require_session_page
from dcore.downloads import DownloadCapture, list_downloads
from dcore.errors import emit_error, parse_error_envelope

MAX_JS_INPUT_BYTES = 1024 * 1024


class DriverArgumentParser(argparse.ArgumentParser):
    json_errors = False

    def error(self, message):
        if self.json_errors:
            emit_error("invalid_arguments", "parse", hint="Review the command arguments and retry.", detail=message)
            self.exit(2)
        super().error(message)


def _resolve_js_input(code=None, code_file=None, code_stdin=False, code_base64=None, stdin_stream=None):
    """Resolve one shell-independent JavaScript input source, bounded to 1 MiB UTF-8."""
    import base64
    choices = sum(value is not None and value is not False for value in (code, code_file, code_stdin, code_base64))
    if choices != 1:
        raise ValueError("Provide exactly one of --code, --code-file, --code-stdin, or --code-base64.")
    if code_file is not None:
        try:
            with open(code_file, "rb") as stream:
                raw = stream.read(MAX_JS_INPUT_BYTES + 1)
        except OSError as exc:
            raise ValueError(f"Cannot read JavaScript code file ({type(exc).__name__}).") from None
        if len(raw) > MAX_JS_INPUT_BYTES:
            raise ValueError("JavaScript input exceeds the 1 MiB limit.")
        try:
            resolved = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("JavaScript code file must be valid UTF-8.") from None
    elif code_stdin:
        stream = stdin_stream if stdin_stream is not None else sys.stdin
        text = stream.read(MAX_JS_INPUT_BYTES + 1)
        if len(text.encode("utf-8")) > MAX_JS_INPUT_BYTES:
            raise ValueError("JavaScript input exceeds the 1 MiB limit.")
        resolved = text
    elif code_base64 is not None:
        if len(code_base64) > ((MAX_JS_INPUT_BYTES + 2) // 3) * 4 + 8:
            raise ValueError("JavaScript input exceeds the 1 MiB limit.")
        try:
            raw = base64.b64decode(code_base64, validate=True)
        except (ValueError, TypeError):
            raise ValueError("--code-base64 must contain valid standard Base64.") from None
        if len(raw) > MAX_JS_INPUT_BYTES:
            raise ValueError("JavaScript input exceeds the 1 MiB limit.")
        try:
            resolved = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("Base64 JavaScript payload must decode as UTF-8.") from None
    else:
        resolved = code
        if len(resolved.encode("utf-8")) > MAX_JS_INPUT_BYTES:
            raise ValueError("JavaScript input exceeds the 1 MiB limit.")
    if not resolved or not resolved.strip():
        raise ValueError("JavaScript input must not be empty.")
    return resolved


def _session_markers(session_id):
    """会话归属标记：session_id + 调试端口 + 浏览器 PID；用于进程清单与安全终止校验。"""
    meta_path = get_session_meta_file(session_id)
    markers, port, browser_pid = [session_id], None, None
    try:
        if os.path.exists(meta_path):
            meta = json.load(open(meta_path, encoding="utf-8"))
            port, browser_pid = meta.get("port"), meta.get("pid")
            if port:
                markers.append(str(port))
            if browser_pid:
                markers.append(str(browser_pid))
    except Exception:
        pass
    return markers, port, browser_pid


def _ps_windows(script, timeout=60):
    import base64 as _b64, subprocess as _sp
    enc = _b64.b64encode(script.encode("utf-16-le")).decode("ascii")
    p = _sp.run(["powershell", "-NoProfile", "-EncodedCommand", enc],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return (p.stdout or "") + (p.stderr or "")


def _marker_matches(cmdline, markers):
    import re
    for marker in markers:
        if not marker:
            continue
        value = str(marker)
        if value.isdigit():
            if re.search(rf"(?<!\d){re.escape(value)}(?!\d)", cmdline):
                return True
        elif value in cmdline:
            return True
    return False


def _matching_processes(markers):
    """跨平台：返回命令行命中任一会话标记的进程 [{pid,name,cmdline}]。"""
    import re as _re, subprocess as _sp
    pattern = "|".join(_re.escape(m) for m in markers if m)
    if not pattern:
        return []
    rows = []
    if os.name == "nt":
        script = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine } | "
                  "ForEach-Object { \"{0}`t{1}`t{2}\" -f $_.ProcessId, $_.Name, (($_.CommandLine -replace '\\s+',' ')) }")
        out = _ps_windows(script)
        for line in out.splitlines():
            parts = line.split("\t", 2)
            if len(parts) == 3 and parts[0].strip().isdigit():
                rows.append({"pid": int(parts[0]), "name": parts[1].strip(), "cmdline": parts[2].strip()[:240]})
    else:
        p = _sp.run(["ps", "-ax", "-o", "pid=,comm=,args="], capture_output=True, text=True, errors="replace", timeout=30)
        rx = _re.compile(pattern)
        for line in (p.stdout or "").splitlines():
            line = line.strip()
            if not line:
                continue
            pid_s, rest = line.split(None, 1)
            if not pid_s.isdigit():
                continue
            if "ps -ax" in rest and rx.search(rest) and int(pid_s) == os.getpid():
                continue  # 跳过自身 ps 查询行误报
            comm, _, args_part = rest.partition(" ")
            full = (comm + " " + args_part).strip()
            if _marker_matches(full, markers):
                rows.append({"pid": int(pid_s), "name": os.path.basename(comm), "cmdline": full[:240]})
    return rows


def cmd_procs(args):
    if not args.session:
        print("ERROR: procs requires --session")
        sys.exit(1)
    markers, port, browser_pid = _session_markers(args.session)
    rows = _matching_processes(markers)
    print("--- Session [%s] processes (markers: %s) ---" % (args.session, markers))
    if not rows:
        print("No matching processes. The browser has not started or has exited.")
        return
    for r in rows:
        role = "browser" if str(r["pid"]) == str(browser_pid) else ("driver/python" if r["name"].lower().startswith("python") else "related")
        print("PID %7d [%12s] %s: %s" % (r["pid"], role, r["name"], r["cmdline"][:160]))
    print("Use kill --pid <PID> to stop one process after checking session ownership. Never kill by image name.")


def cmd_kill(args):
    if not args.session or not args.pid:
        print("ERROR: kill requires --session and --pid; only one process from the current session is allowed")
        sys.exit(1)
    if args.pid == os.getpid():
        print("ERROR: Refusing to terminate the current driver process")
        sys.exit(1)
    markers, _, _ = _session_markers(args.session)
    cmdline = ""
    name = ""
    if os.name == "nt":
        script = ("$p=Get-CimInstance Win32_Process -Filter \"ProcessId=%d\"; "
                  "if($p){ \"{0}`t{1}`t{2}\" -f $p.ProcessId, $p.Name, $p.CommandLine } else { 'MISSING' }") % args.pid
        out = _ps_windows(script).strip()
        if not out or "MISSING" in out:
            print("ERROR: PID %d was not found" % args.pid)
            sys.exit(1)
        parts = out.split("\t", 2)
        name = parts[1].strip() if len(parts) > 1 else ""
        cmdline = parts[2] if len(parts) > 2 else (parts[1] if len(parts) > 1 else "")
    else:
        import subprocess as _sp
        p = _sp.run(["ps", "-ax", "-o", "pid=,comm=,args="], capture_output=True, text=True, errors="replace", timeout=30)
        for line in (p.stdout or "").splitlines():
            pid_s, rest = line.strip().split(None, 1)
            if pid_s == str(args.pid):
                comm, _, args_part = rest.partition(" ")
                name, cmdline = os.path.basename(comm), (comm + " " + args_part).strip()
                break
        if not cmdline:
            print("ERROR: PID %d was not found" % args.pid)
            sys.exit(1)
    if not _marker_matches(cmdline, markers):
        print("ERROR: PID %d does not match the session markers; refusing to terminate it. cmdline=%s" % (args.pid, cmdline[:160]))
        sys.exit(1)
    if os.name == "nt":
        import subprocess as _sp
        r = _sp.run(["taskkill", "/F", "/PID", str(args.pid)], capture_output=True, text=True, errors="replace")
        ok = (r.returncode == 0)
    else:
        import signal as _sg
        try:
            os.kill(args.pid, _sg.SIGKILL)
            ok = True
        except Exception:
            ok = False
    print(("SUCCESS: Session process terminated" if ok else "ERROR: Could not terminate the process") + " PID=%d [%s] cmdline=%s" % (args.pid, name, cmdline[:120]))
    if not ok:
        sys.exit(1)


def _main_impl():
    parser = DriverArgumentParser(description="Web E2E Privacy-Hardened Testing Driver")
    parser.json_errors = "--json-errors" in sys.argv[1:]
    parser.add_argument("command", choices=["init", "tabs", "dump", "act", "check_style", "crop", "js", "api", "downloads", "upload", "fingerprint", "wiki", "goal", "verify", "add-prefix", "nav", "close", "cleanup", "report", "proto", "procs", "kill"])
    parser.add_argument("--session", default=None, help="Session ID; init generates one if omitted")
    parser.add_argument("--json-errors", action="store_true", help="Emit structured JSON for errors; success output is unchanged")
    parser.add_argument("--prefixes", nargs="+", help="Space-separated trusted URL prefixes")
    parser.add_argument("--browser-path", default="edge", help="edge, chrome, or an absolute browser executable path")
    parser.add_argument("--start-url", help="Initial URL; defaults to the first prefix")
    parser.add_argument("--tab", help="Trusted tab handle, such as tab_0")
    parser.add_argument("--files", nargs="+", default=[], help="upload: one or more local file paths")
    parser.add_argument("--nth", type=int, default=-1, help="upload: zero-based input index; -1 selects all")
    parser.add_argument("--filechooser", action="store_true", help="upload: use the file chooser event")
    parser.add_argument("--action", choices=["click", "fill"])
    parser.add_argument("--id", type=int, help="Element ID for act or proto tap")
    parser.add_argument("--ref", type=int, help="Alias for --id in proto tap")
    parser.add_argument("--text", default="", help="Text for fill")
    parser.add_argument("--output", default="element_crop.png", help="Output path for a cropped screenshot")
    parser.add_argument("--code", default=None, help="JavaScript to execute with js (inline compatibility mode)")
    parser.add_argument("--code-file", default=None, help="js: read UTF-8 JavaScript from a local file (max 1 MiB)")
    parser.add_argument("--code-stdin", action="store_true", help="js: read JavaScript from stdin (max 1 MiB)")
    parser.add_argument("--code-base64", default=None, help="js: read standard Base64-encoded UTF-8 JavaScript (max 1 MiB)")
    parser.add_argument("--code-kind", choices=("legacy", "expression", "body", "function"), default="legacy",
                        help="js: explicit evaluation wrapper; legacy preserves the historical heuristic")
    parser.add_argument("--deep", action="store_true", help="dump: include opt-in ARIA and geometry diagnostics")
    parser.add_argument("--branch", default="main", help="Branch path, such as main/approval")
    parser.add_argument("--shot", action="store_true", help="Capture a screenshot as evidence")
    parser.add_argument("--out", default=".", help="Parent directory for report/ or proto/ artifacts")
    parser.add_argument("--title", default="", help="Test goal title")
    parser.add_argument("--expected", default="", help="Expected result for the goal")
    parser.add_argument("--gid", type=int, default=None, help="Goal ID to verify")
    parser.add_argument("--pass", dest="passed", action="store_true", help="Mark the goal as passed")
    parser.add_argument("--fail", dest="failed", action="store_true", help="Mark the goal as failed and record a bug")
    parser.add_argument("--actual", default="", help="Observed result for verify")
    parser.add_argument("--note", default="", help="Note for the api command")
    parser.add_argument("--last", type=int, default=None, help="Show only the N most recently recorded requests; does not add a step")
    parser.add_argument("--filter", default=None, help="Filter captured requests by method, URL, parameters, response, or purpose")
    parser.add_argument("--switch", default=None, help="tabs: set tab_N as the default tab for later commands")
    parser.add_argument("--hook-messages", action="store_true", help="init: capture short-lived frontend messages in the step's msgs field")
    parser.add_argument("--purpose", default="", help="Why this step is performed; shown under its goal in the report")
    parser.add_argument("--evidence", default=None, help="Evidence target: css:<selector>, text:<text>, a data-agent-id, or plain text")
    parser.add_argument("--under-gid", type=int, default=None, help="Assign this step to a goal ID; defaults to the active goal")
    parser.add_argument("--parent-gid", type=int, default=None, help="Parent goal ID for a subgoal")
    parser.add_argument("--nav", default=None, help="nav: set breadcrumbs, such as 'Menu A > Section B > Page C'")
    parser.add_argument("--wiki-cmd", default=None, help="Wiki subcommand, such as lookup, write, or postmortem")
    parser.add_argument("--wiki-terms", nargs="+", default=None, help="Wiki review: specific task, target, and observed-symptom terms")
    parser.add_argument("--wiki-candidates-json", default=None, help="Wiki review decision: candidate summaries from the current index")
    parser.add_argument("--wiki-review-searches", default=None, help="Wiki review: JSON array of searched domains and query terms")
    parser.add_argument("--outcome", choices=["new", "update"], default=None, help="Wiki review disposition")
    parser.add_argument("--classification", choices=["technical", "business"], default=None, help="Wiki card domain")
    parser.add_argument("--rationale", default="", help="Rationale for the explicit Wiki review decision")
    parser.add_argument("--update-target", default=None, help="Exact indexed rel/path selected for a Wiki update")
    parser.add_argument("--review-evidence", default="", help="Observed reusable evidence for a reviewed Wiki decision")
    parser.add_argument("--project", default=None, help="Project identifier for Wiki commands")
    parser.add_argument("--keyword", default=None, help="Wiki search keyword")
    parser.add_argument("--symptom", default="", help="Symptom for a Wiki card")
    parser.add_argument("--solution", default="", help="Solution for a Wiki card")
    parser.add_argument("--tech-key", default=None, help="Technology pattern key for a Wiki card")
    parser.add_argument("--root-cause", default="", help="Root cause for a Wiki card")
    parser.add_argument("--tags", default="", help="Tags for a Wiki card")
    parser.add_argument("--threshold", type=int, default=2, help="Retry threshold for wiki postmortem")
    parser.add_argument("--auto-write", action="store_true", help="Write reusable findings during wiki postmortem")
    parser.add_argument("--retry-count", type=int, default=0, help="Retry count for wiki note")
    parser.add_argument("--business-bug", action="store_true", help="Mark a wiki note as a business bug")
    parser.add_argument("--file", default="", help="Wiki card path for deprecate")
    parser.add_argument("--reason", default="", help="Reason for deprecating the Wiki card")
    # ---- 原型模式（proto）参数 ----
    parser.add_argument("--proto-cmd", default=None, help="Prototype subcommand: init, pages, scan, tap, scroll, exclude, note, emit, status, coverage, resolve, or flow")
    parser.add_argument("--diff", action="store_true", help="proto scan: show the structured diff since the previous snapshot")
    parser.add_argument("--flow-action", choices=["list", "register", "add-step", "update"], default=None, help="proto flow: ledger operation")
    parser.add_argument("--flow-id", default=None, help="proto flow: stable flow ID")
    parser.add_argument("--step-id", default=None, help="proto flow: stable step ID")
    parser.add_argument("--flow-status", choices=["planned", "in_progress", "verified", "unresolved", "blocked", "not_applicable"], default=None, help="proto flow update: step status")
    parser.add_argument("--description", default=None, help="proto flow: step description")
    parser.add_argument("--observed", default=None, help="proto flow update: actual observation; required for verified")
    parser.add_argument("--branch-key", default=None, help="proto flow: outcome branch key")
    parser.add_argument("--step-source", default=None, help="proto flow: reference to the prototype or acceptance criteria")
    parser.add_argument("--task-id", default=None, help="proto resolve: exploration task ID")
    parser.add_argument("--resolve-status", choices=["completed", "unreachable"], default=None, help="proto resolve: task resolution status")
    parser.add_argument("--proof-json", default=None, help="proto resolve: structured evidence JSON; --reason is explanatory only")
    parser.add_argument("--incomplete-reason", default=None, help="Reason for accepting gaps; required with proto emit --force-incomplete")
    parser.add_argument("--force-incomplete", action="store_true", help="proto emit: generate a marked incomplete draft; requires --incomplete-reason")
    parser.add_argument("--confirm", action="store_true", help="proto tap: compatibility flag; captures confirmation dialogs before clicking the affirmative button by default")
    parser.add_argument("--no-revert", action="store_true", help="proto tap: leave the opened overlay in place")
    parser.add_argument("--to", default=None, help="proto scroll: bottom, top, or a pixel offset")
    parser.add_argument("--selector", default=None, help="proto scroll: CSS selector for the scroll container")
    parser.add_argument("--rule", default=None, help="proto exclude: css:<selector> or text:<text>")
    parser.add_argument("--source", default=None, help="proto exclude: source of the exclusion rule")
    parser.add_argument("--page", default=None, help="proto scan/note: registered page name")
    parser.add_argument("--add-current", default=None, help="proto pages: register the current page under this name")
    parser.add_argument("--scope-status", choices=["included", "excluded", "pending", "jump_target"], default=None, help="proto pages/scope: semantic scope decision")
    parser.add_argument("--scope-reason", default="", help="proto scope: reason for the scope decision")
    parser.add_argument("--remove", default=None, help="proto pages: remove the named page from the list")
    parser.add_argument("--pages", nargs="+", default=None, help="proto emit/frontier-review: select pages")
    parser.add_argument("--list", action="store_true", help="proto pages: list registered pages")
    parser.add_argument("--name", default="", help="proto probe-show/save/run: probe name")
    parser.add_argument("--match", default="", help="proto probe-list/save: pattern the probe applies to")
    parser.add_argument("--desc", default="", help="proto probe-save: probe description")
    parser.add_argument("--pid", type=int, help="kill: PID of a process from the current session")
    parser.add_argument("--budget-seconds", type=float, default=None, help="proto traverse: command time budget in seconds")
    parser.add_argument("--max-rounds", type=int, default=None, help="proto traverse: maximum structural scan rounds")
    parser.add_argument("--auto-tap", action="store_true", help="proto traverse: explore classified actions, capture results, and leave unknown effects for review")
    parser.add_argument("--auto-branch", action="store_true", help="proto traverse: revisit branch states in auto-tap mode")

    args = parser.parse_args()
    parser.json_errors = args.json_errors
    if args.command == "js":
        try:
            args.code = _resolve_js_input(args.code, args.code_file, args.code_stdin, args.code_base64)
        except ValueError as exc:
            parser.error(str(exc))

    # cleanup 支持无 --session 的全量清理模式，需在防呆检查前处理
    if args.command == "cleanup":
        cleanup_residue(args.session)
        return

    # 进程治理：procs 只读清单 / kill 校验式单进程终止；只依赖会话元数据，不依赖浏览器在线
    if args.command in ("procs", "kill"):
        if args.command == "procs":
            cmd_procs(args)
        else:
            cmd_kill(args)
        return

    # wiki index/search/stats 不需要 session，需在防呆检查前处理
    if args.command == "wiki" and args.wiki_cmd in ("index", "search", "stats"):
        import subprocess as _sp
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wiki.py")
        if args.wiki_cmd == "index":
            cmd = [sys.executable, script, "index"]
        elif args.wiki_cmd == "search":
            cmd = [sys.executable, script, "search", "--keyword", args.keyword]
        else:
            cmd = [sys.executable, script, "stats"]
        _sp.run(cmd)
        return

    # 防呆兜底：如果没给 session，init 自动赋予一个随机 ID；其他命令则必须要求指定 session
    session_id = args.session
    if not session_id:
        if args.command == "init" or (args.command == "proto" and args.proto_cmd == "init"):
            session_id = generate_random_session_id()
        elif args.command == "proto" and args.proto_cmd in ("probe-list", "probe-show", "probe-save"):
            session_id = ""  # 探针库管理不依赖会话
        else:
            print("ERROR: This command requires --session <ID>")
            sys.exit(1)

    if args.command == "init":
        if not args.prefixes:
            print("ERROR: init requires at least one trusted URL through --prefixes")
            sys.exit(1)
        init_session(session_id, args.prefixes, args.browser_path, args.start_url, hook_messages=args.hook_messages)
        return

    if args.command == "downloads":
        try:
            print(json.dumps(list(list_downloads(session_id)), ensure_ascii=False, indent=2))
        except FileNotFoundError:
            parser.error("downloads: No step records exist for this session")
        return

    if args.command == "tabs":
        list_tabs(session_id, switch=args.switch)
        return

    if args.command == "add-prefix":
        if not args.prefixes:
            print("ERROR: add-prefix requires --prefixes <trusted-host>")
            sys.exit(1)
        add_prefix(session_id, args.prefixes)
        return

    if args.command == "nav":
        nav_val = args.nav or args.purpose
        if not nav_val:
            print("ERROR: nav requires --nav (or --purpose), for example 'Menu A > Section B > Page C'")
            sys.exit(1)
        set_nav(session_id, nav_val)
        return

    if args.command == "close":
        close_session(session_id)
        return

    if args.command == "report":
        from report import main as report_main
        report_main(["--session", session_id, "--out", args.out])
        return

    if args.command == "goal":
        if not args.title:
            print("ERROR: goal requires --title <title>")
            sys.exit(1)
        # 连接页面获取当前 URL，作为目标登记时的页面上下文
        cur_url = ""
        try:
            with guarded_session(session_id, args.tab) as page:
                cur_url = require_session_page(session_id, page)
        except Exception:
            pass
        gid = add_goal(session_id, args.title, args.expected, cur_url, parent_gid=args.parent_gid)
        print(f"SUCCESS: Registered goal #{gid}: {args.title}")
        if args.parent_gid:
            print(f"  Parent goal: #{args.parent_gid}")
        print(f"  Expected: {args.expected or '(not provided)'}")
        print(f"  Page: {cur_url or '(not connected)'}")
        return

    if args.command == "verify":
        if args.gid is None:
            print("ERROR: verify requires --gid <goal-id>")
            sys.exit(1)
        if args.passed == args.failed:
            print("ERROR: verify requires exactly one of --pass or --fail")
            sys.exit(1)
        # Preserve each verification attempt at its actual point in the timeline.
        goals = load_goals(session_id)
        target = next((g for g in goals if g["id"] == args.gid), None)
        if target is None:
            parser.error(f"verify: Goal #{args.gid} does not exist")
        passed = args.passed
        cur_url = ""
        nav = []
        p = browser = _cdp_stop = None
        try:
            p, browser, page, _, _cdp_get, _cdp_stop = resolve_target_page(session_id, args.tab)
            cur_url = require_session_page(session_id, page)
            nav = resolve_nav(page, session_id)
            cur_url = require_session_page(session_id, page)
        except Exception:
            page = None
            cur_url, nav = "", []
        v_detail = f"校验目标 #{args.gid}: {'通过' if passed else '失败(BUG)'} - {args.actual}"
        try:
            seq = append_step(session_id, args.branch, "verify", v_detail, cur_url,
                              nav=nav, gid=args.gid, purpose=args.actual or f"校验目标 #{args.gid}",
                              extra={"verification": {"status": "pass" if passed else "fail", "actual": args.actual}})
            target["status"] = "pass" if passed else "fail"
            target["actual"] = args.actual
            target["bug"] = not passed
            save_goals(session_id, goals)
            state = load_state(session_id)
            if state.get("current_gid") == args.gid:
                state["current_gid"] = target.get("parent_gid")
                save_state(session_id, state)
            readiness = {"status": "page_unavailable", "captured": False}
            if page is not None:
                readiness = {}
                fields = {}
                try:
                    shot_name, _, ev = capture_shot_dedup(
                        page, session_id, seq, purpose=f"校验目标 #{args.gid}", nav=nav,
                        evidence=args.evidence, dedup=False, readiness=readiness)
                    fields.update({k: v for k, v in (("shot", shot_name), ("evidence", ev)) if v})
                except Exception as exc:
                    readiness.update(status="capture_failed", captured=False)
                    print(f"WARN: Could not collect complete verification screenshot evidence: {type(exc).__name__}", file=sys.stderr)
                patch_step(session_id, seq, shot_readiness=readiness, **fields)
                try:
                    apis = _cdp_get() if _cdp_get else []
                    if apis:
                        patch_step(session_id, seq, apis=apis)
                except Exception as exc:
                    print(f"WARN: Could not collect verification API evidence: {type(exc).__name__}", file=sys.stderr)
            else:
                patch_step(session_id, seq, shot_readiness=readiness)
        finally:
            if _cdp_stop:
                _cdp_stop()
            if browser:
                browser.close()
            if p:
                p.stop()
        status = "PASS" if passed else "FAIL (bug)"
        print(f"SUCCESS: Goal #{args.gid} verification: {status}")
        print(f"  Actual: {args.actual or '(not provided)'}")
        print(f"  Page: {cur_url or '(not connected)'}")
        return

    if args.command == "upload":
        if not args.files:
            print("ERROR: upload requires at least one path through --files")
            sys.exit(1)
        import subprocess as _sp
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "upload.py")
        cmd = [sys.executable, script, "--session", session_id, "--files"] + args.files
        if args.selector:
            cmd += ["--selector", args.selector]
        if args.nth != -1:
            cmd += ["--nth", str(args.nth)]
        if args.filechooser:
            cmd += ["--filechooser"]
        if args.tab:
            cmd += ["--tab", args.tab]
        if args.purpose:
            cmd += ["--purpose", args.purpose]
        res = _sp.run(cmd)
        sys.exit(res.returncode)

    if args.command == "api" and (args.last or args.filter):
        # 回查模式：检索历史步骤中已捕获的接口（只读，不注入拦截器、不新建步骤）
        rows = query_captured_apis(session_id, last=args.last, filter_kw=args.filter)
        if not rows:
            print("SUCCESS: No matching recorded requests (filter=%s, last=%s)." % (args.filter, args.last))
        else:
            print("SUCCESS: Found %d recorded requests%s:" % (len(rows), (" (filter=%s)" % args.filter) if args.filter else ""))
            for r in rows:
                print("  [step#%s][%s] %s (status=%s)" % (r["seq"], r["method"], r["url"], r["status"]))
                if r["purpose"]:
                    print("      Purpose: %s" % r["purpose"][:80])
                if r["params"]:
                    print("      Request: %s" % r["params"][:200])
                if r["response"]:
                    print("      Response: %s" % r["response"][:300])
        raise SystemExit(0)
    if args.command == "api":
        # 注入接口拦截器并读取当前已捕获的接口日志，作为独立步骤记录
        p, browser, page, _, _cdp_get, _cdp_stop = resolve_target_page(session_id, args.tab)
        try:
            inject_api_hook(page)
            apis = drain_cdp_network(page)
            if _cdp_get:
                apis = apis + _cdp_get()
            if not apis:
                with open(get_session_meta_file(session_id), encoding="utf-8") as stream:
                    apis = drain_api_log(page, json.load(stream).get("prefixes", []))
            note = args.note or "接口调用记录"
            nav = resolve_nav(page, session_id)
            gid = args.under_gid if args.under_gid is not None else (get_current_goal(session_id) or {}).get("id")
            append_step(session_id, args.branch, "api", note, require_session_page(session_id, page), apis=apis, nav=nav, gid=gid)
            if apis:
                print(f"SUCCESS: Captured {len(apis)} requests:")
                for a in apis:
                    print(f"  [{a.get('method','?')}] {a.get('url','')} (status={a.get('status','?')})")
            else:
                print("SUCCESS: API capture installed. No requests have been recorded yet.")
        finally:
            browser.close()
            p.stop()
            if _cdp_stop:
                _cdp_stop()
        return

    if args.command == "fingerprint":
        # 执行技术栈指纹探针
        import subprocess as _sp
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wiki.py")
        cmd = [sys.executable, script, "fingerprint", "--session", session_id]
        if args.tab:
            cmd += ["--tab", args.tab]
        _sp.run(cmd)
        return

    if args.command == "wiki":
        # 委托 wiki.py 子命令
        import subprocess as _sp
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wiki.py")
        if args.wiki_cmd == "review":
            if not args.wiki_terms:
                parser.error("wiki review requires --wiki-terms")
            cmd = [sys.executable, script, "review", "--session", session_id, "--keyword", *args.wiki_terms]
            if args.project:
                cmd += ["--project", args.project]
        elif args.wiki_cmd == "review-body":
            if not args.file:
                parser.error("wiki review-body requires --file <indexed-rel-path>")
            cmd = [sys.executable, script, "review-body", "--session", session_id, "--file", args.file]
        elif args.wiki_cmd == "review-decision":
            required = (args.wiki_review_searches, args.wiki_candidates_json, args.outcome,
                        args.classification, args.rationale, args.review_evidence)
            if not all(required):
                parser.error("review-decision requires searches, candidates, outcome, classification, rationale, and evidence")
            cmd = [sys.executable, script, "review-decision", "--session", session_id,
                   "--searches", args.wiki_review_searches, "--candidates-json", args.wiki_candidates_json,
                   "--outcome", args.outcome, "--classification", args.classification,
                   "--rationale", args.rationale, "--evidence", args.review_evidence]
            if args.update_target:
                cmd += ["--update-target", args.update_target]
        elif args.wiki_cmd == "fingerprint":
            cmd = [sys.executable, script, "fingerprint", "--session", session_id]
            if args.tab:
                cmd += ["--tab", args.tab]
        elif args.wiki_cmd == "lookup":
            cmd = [sys.executable, script, "lookup", "--session", session_id]
            if args.project: cmd += ["--project", args.project]
            if args.keyword: cmd += ["--keyword", args.keyword]
            if args.tab: cmd += ["--tab", args.tab]
        elif args.wiki_cmd == "probe":
            cmd = [sys.executable, script, "probe", "--session", session_id]
            if args.project: cmd += ["--project", args.project]
            if args.tab: cmd += ["--tab", args.tab]
        elif args.wiki_cmd == "write":
            required = (args.wiki_review_searches, args.wiki_candidates_json, args.outcome,
                        args.classification, args.rationale, args.review_evidence)
            if not all(required):
                parser.error("wiki write requires a complete current review decision")
            cmd = [sys.executable, script, "write", "--session", session_id,
                   "--title", args.title, "--symptom", args.symptom, "--solution", args.solution,
                   "--review-decision", args.outcome, "--review-classification", args.classification,
                   "--review-searches", args.wiki_review_searches, "--review-candidates", args.wiki_candidates_json,
                   "--review-rationale", args.rationale, "--review-evidence", args.review_evidence]
            if args.update_target:
                cmd += ["--review-target", args.update_target]
            if args.project: cmd += ["--project", args.project]
            if args.tech_key: cmd += ["--tech-key", args.tech_key]
            if args.root_cause: cmd += ["--root-cause", args.root_cause]
            if args.tags: cmd += ["--tags", args.tags]
        elif args.wiki_cmd == "postmortem":
            cmd = [sys.executable, script, "postmortem", "--session", session_id,
                   "--threshold", str(args.threshold)]
            if args.project: cmd += ["--project", args.project]
            if args.tech_key: cmd += ["--tech-key", args.tech_key]
            if args.auto_write: cmd += ["--auto-write"]
        elif args.wiki_cmd == "index":
            cmd = [sys.executable, script, "index"]
        elif args.wiki_cmd == "search":
            cmd = [sys.executable, script, "search", "--keyword", args.keyword]
        elif args.wiki_cmd == "stats":
            cmd = [sys.executable, script, "stats"]
        elif args.wiki_cmd == "note":
            cmd = [sys.executable, script, "note", "--session", session_id,
                   "--title", args.title, "--symptom", args.symptom, "--solution", args.solution,
                   "--retry-count", str(args.retry_count)]
            if args.project: cmd += ["--project", args.project]
            if args.tech_key: cmd += ["--tech-key", args.tech_key]
            if args.root_cause: cmd += ["--root-cause", args.root_cause]
            if args.tags: cmd += ["--tags", args.tags]
            if args.business_bug: cmd += ["--business-bug"]
        elif args.wiki_cmd == "commit":
            cmd = [sys.executable, script, "commit", "--session", session_id]
            if args.project: cmd += ["--project", args.project]
            if args.tech_key: cmd += ["--tech-key", args.tech_key]
        elif args.wiki_cmd == "deprecate":
            cmd = [sys.executable, script, "deprecate", "--session", session_id, "--file", args.file]
            if args.reason: cmd += ["--reason", args.reason]
        else:
            parser.error("wiki requires a recognized --wiki-cmd")
        result = _sp.run(cmd)
        if args.wiki_cmd in ("write", "review", "review-body", "review-decision"):
            sys.exit(result.returncode)
        return

    if args.command == "proto":
        # 原型模式：委托 proto.py（样式参考产物，无截图/无wiki/无report）
        if not args.proto_cmd:
            print("ERROR: proto requires --proto-cmd (init/pages/scan/tap/scroll/exclude/note/emit/status)")
            sys.exit(1)
        import subprocess as _sp
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "proto.py")
        cmd = [sys.executable, script, args.proto_cmd]
        if session_id:
            cmd += ["--session", session_id]
        if args.prefixes: cmd += ["--prefixes"] + args.prefixes
        if args.browser_path: cmd += ["--browser-path", args.browser_path]
        if args.start_url: cmd += ["--start-url", args.start_url]
        if args.tab: cmd += ["--tab", args.tab]
        if args.action: cmd += ["--action", args.action]
        if args.text: cmd += ["--text", args.text]
        ref_val = args.ref if args.ref is not None else args.id
        if ref_val is not None: cmd += ["--ref", str(ref_val)]
        if args.out and args.out != ".": cmd += ["--out", args.out]
        if args.project: cmd += ["--project", args.project]
        if args.title: cmd += ["--title", args.title]
        if args.page: cmd += ["--page", args.page]
        if args.diff: cmd += ["--diff"]
        if args.flow_action: cmd += ["--flow-action", args.flow_action]
        if args.flow_id: cmd += ["--flow-id", args.flow_id]
        if args.step_id: cmd += ["--step-id", args.step_id]
        if args.flow_status: cmd += ["--flow-status", args.flow_status]
        if args.description: cmd += ["--description", args.description]
        if args.expected and args.proto_cmd == "flow": cmd += ["--expected", args.expected]
        if args.observed and args.proto_cmd == "flow": cmd += ["--observed", args.observed]
        if args.branch_key and args.proto_cmd == "flow": cmd += ["--branch-key", args.branch_key]
        if args.step_source and args.proto_cmd == "flow": cmd += ["--step-source", args.step_source]
        if args.evidence: cmd += ["--evidence", args.evidence]
        if args.to: cmd += ["--to", args.to]
        if args.selector: cmd += ["--selector", args.selector]
        if args.rule: cmd += ["--rule", args.rule]
        if args.source: cmd += ["--source", args.source]
        if args.add_current: cmd += ["--add-current", args.add_current]
        if args.scope_status: cmd += ["--scope-status", args.scope_status]
        if args.scope_reason: cmd += ["--scope-reason", args.scope_reason]
        if args.remove: cmd += ["--remove", args.remove]
        if getattr(args, "pages", None): cmd += ["--pages"] + args.pages
        if args.list: cmd += ["--list"]
        if args.confirm: cmd += ["--confirm"]
        if args.no_revert: cmd += ["--no-revert"]
        if args.name: cmd += ["--name", args.name]
        if args.match: cmd += ["--match", args.match]
        if args.desc: cmd += ["--desc", args.desc]
        if args.file: cmd += ["--file", args.file]
        if args.task_id: cmd += ["--task-id", args.task_id]
        if args.resolve_status: cmd += ["--resolve-status", args.resolve_status]
        if args.proof_json: cmd += ["--proof-json", args.proof_json]
        if args.reason: cmd += ["--reason", args.reason]
        if args.force_incomplete: cmd += ["--force-incomplete"]
        if args.incomplete_reason: cmd += ["--incomplete-reason", args.incomplete_reason]
        if getattr(args, "budget_seconds", None) is not None: cmd += ["--budget-seconds", str(args.budget_seconds)]
        if getattr(args, "max_rounds", None) is not None: cmd += ["--max-rounds", str(args.max_rounds)]
        if getattr(args, "auto_tap", False): cmd += ["--auto-tap"]
        if getattr(args, "auto_branch", False): cmd += ["--auto-branch"]
        if args.json_errors:
            result = _sp.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if result.returncode:
                payload = parse_error_envelope(result.stderr or "")
                if payload is not None:
                    sys.stderr.write(json.dumps(payload,ensure_ascii=False,separators=(",",":")) + "\n")
                else:
                    emit_error("proto_command_failed", "child_process", target={"kind":"command","command":args.proto_cmd},
                               hint="Review the proto command diagnostic; session state may have changed before failure.",
                               detail=(result.stderr or result.stdout or "child process failed")[-500:])
                raise SystemExit(result.returncode)
            if result.stdout:
                sys.stdout.write(result.stdout)
            if result.stderr:
                sys.stderr.write(result.stderr)
        else:
            result = _sp.run(cmd)
            if result.returncode:
                raise SystemExit(result.returncode)
        return

    # 获取页面上下文并执行操作
    p, browser, page, _, _cdp_get, _cdp_stop = resolve_target_page(session_id, args.tab)
    tracker = None
    seq = None
    try:
        # 加载会话白名单前缀
        with open(get_session_meta_file(session_id), "r", encoding="utf-8") as f:
            _meta = json.load(f)
        _prefixes = _meta.get("prefixes", [])
        # 操作前检测：当前页面是否在白名单内（强约束，禁止静默访问非白名单页面）
        if not check_page_whitelist(session_id, page, _prefixes):
            return
        if args.command in ("act", "js") and (args.command != "js" or args.code):
            tracker = DownloadCapture(browser, page, session_id, _prefixes)
            if not tracker.available:
                print("WARN: Download capture is unavailable. Download coverage for this step is unknown.", file=sys.stderr)
        if args.command == "dump":
            dump_ui(page, session_id, args.branch, True, purpose=args.purpose, gid_override=args.under_gid, cdp_get=_cdp_get, evidence=args.evidence, deep=args.deep)  # 自动截图+存档元素清单
        elif args.command == "act":
            seq = do_action(page, session_id, args.branch, args.action, args.id, args.text, True, purpose=args.purpose, gid_override=args.under_gid, pw=p, cdp_get=_cdp_get, evidence=args.evidence, deep=args.deep)  # 自动截图+高亮+标注
        elif args.command == "check_style":
            check_style(page, session_id, args.branch, args.shot, purpose=args.purpose, gid_override=args.under_gid, cdp_get=_cdp_get, evidence=args.evidence)
        elif args.command == "crop":
            crop_element(page, args.id, args.output)
        elif args.command == "js":
            if not args.code:
                print("ERROR: js requires --code <JavaScript>")
                sys.exit(1)
            seq = run_js(page, session_id, args.branch, args.code, True, purpose=args.purpose, gid_override=args.under_gid, cdp_get=_cdp_get, evidence=args.evidence, code_kind=None if args.code_kind == "legacy" else args.code_kind, json_errors=args.json_errors)
    finally:
        try:
            if tracker:
                try:
                    rows = tracker.collect(wait_ms=500 if tracker.events else 0)
                    if seq is not None:
                        if rows or not tracker.available:
                            patch_step(session_id, seq, downloads=rows,
                                       download_probe="observed" if tracker.available else "unavailable")
                    elif rows:
                        # The action may have failed after the browser started a download.
                        append_step(session_id, args.branch, "downloads", "操作未完成时观察到下载",
                                    rows[0].get("source_url", ""), purpose=args.purpose,
                                    gid=(args.under_gid if args.under_gid is not None else (get_current_goal(session_id) or {}).get("id")),
                                    extra={"downloads": rows, "download_probe": "observed"})
                    if rows:
                        print(f"DOWNLOADS: Observed {len(rows)} downloads. Check status with downloads --session {session_id}.")
                finally:
                    tracker.close()
        finally:
            if _cdp_stop:
                _cdp_stop()
            browser.close()
            p.stop()


def main():
    json_errors = "--json-errors" in sys.argv[1:]
    try:
        return _main_impl()
    except SystemExit:
        raise
    except Exception as exc:
        if json_errors:
            exc_text=str(exc)
            if exc_text.startswith("js_execution_failed:"):
                emit_error("js_execution_failed", "action", target={"kind":"command","command":"js"},
                           hint="Review the JavaScript source and current authorized page state.", detail=exc_text.split(":",1)[1])
            else:
                emit_error("driver_failure", "unknown", hint="Review the phase-specific diagnostic and retry only after confirming the session state.",
                           detail=type(exc).__name__)
        else:
            print(f"ERROR: {type(exc).__name__}", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
