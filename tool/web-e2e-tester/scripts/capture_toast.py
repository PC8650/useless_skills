#!/usr/bin/env python3
"""挂载 MutationObserver / 全局事件监听，抓取页面上的错误提示、Toast、Notification。

用法示例：
    # 先挂载监听，随后自行操作页面，最后读取捕获内容
    python scripts/capture_toast.py --session test_sess_01 --duration 3 --keywords "错误|失败|必填|不能为空|请上传"
"""
import argparse
import json
import os
import re
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import enc_boot
from session_guard import guarded_session, require_session_page


def main():
    parser = argparse.ArgumentParser(description="Capture toast and error messages from the page")
    parser.add_argument("--session", required=True, help="Session ID")
    parser.add_argument("--duration", type=float, default=3, help="Maximum observation time in seconds; observation continues after a match")
    parser.add_argument("--keywords", default="错误|失败|必填|不能为空|请填写|请选择|请上传|格式不对|操作成功|确定提交",
                        help="Message regex; leave empty to disable filtering")
    parser.add_argument("--shot", action="store_true",
                        help="Capture a screenshot immediately when a message matches")
    parser.add_argument("--out", default=None, help="Screenshot path; defaults to the session shots directory")
    parser.add_argument("--tab", help="Trusted tab handle, such as tab_0")
    args = parser.parse_args()
    kw = re.compile(args.keywords) if args.keywords else None

    with guarded_session(args.session, args.tab) as page:
        def check():
            return require_session_page(args.session, page)
        check()
        page.bring_to_front()

        js_code = """
        if (window.__toastObserver) window.__toastObserver.disconnect();
        window.__toastLogs = [];
        window.__toastObserver = new MutationObserver(function(recs){
            recs.forEach(function(r){
                if (r.type === 'childList') {
                    [].slice.call(r.addedNodes).forEach(function(n){
                        if (n.nodeType === 1 && n.textContent) {
                            var t = n.textContent.trim().replace(/\\s+/g, ' ');
                            if (t) window.__toastLogs.push(t);
                        }
                    });
                }
            });
        });
        window.__toastObserver.observe(document.body, {childList: true, subtree: true});
        window.__toastErr = [];
        window.addEventListener('error', function(e){ window.__toastErr.push(e.message); });
        window.addEventListener('unhandledrejection', function(e){ window.__toastErr.push(String(e.reason)); });
        'mounted';
        """
        check()
        page.evaluate(js_code)

        # 轮询式探测：一旦出现可见提示立即（可选）截图，避免固定 sleep 错过短命 Toast
        # （Toast 常在 1~3 秒后自动关闭，睡满 duration 再读往往已读不到）
        deadline = time.time() + max(0.5, args.duration)
        result = {"logs": [], "errs": [], "msgs": [], "shots": []}
        seen = set()
        shot_done = False
        sels = (".el-message, .el-notification, .el-message-box, .ant-message, "
                ".ant-notification, .van-toast, .vant-toast, .layui-layer-msg, "
                ".toast, .message, .el-message__content, .ant-message-notice, [role=\"alert\"]")
        while time.time() < deadline:
            check()
            vis = page.evaluate("""(sels) => {
                const out = [];
                document.querySelectorAll(sels).forEach(el => {
                    const r = el.getBoundingClientRect();
                    if (r.width > 0 && r.height > 0) {
                        const t = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
                        if (t) out.push(t);
                    }
                });
                return out;
            }""", sels)
            for t in (vis or []):
                if t not in seen:
                    seen.add(t)
                    result["msgs"].append(t)
            hit = [t for t in result["msgs"] if (kw is None or kw.search(t))]
            if hit and args.shot and not shot_done:
                fn = args.out or os.path.join(
                    tempfile.gettempdir(), "agent_web_e2e_sessions",
                    f"shots_{args.session}",
                    f"toast_{time.strftime('%Y%m%d_%H%M%S')}_{os.getpid() % 10000}.png")
                try:
                    os.makedirs(os.path.dirname(fn), exist_ok=True)
                    # 与 driver 一致：截图前激活标签页；否则非激活 tab 的合成器不产出新帧，
                    # screenshot 会等帧而阻塞/超时（driver 侧实测同类问题达 1.7~5s）
                    try:
                        page.bring_to_front()
                    except Exception:
                        pass
                    check()
                    image = page.screenshot(timeout=5000, caret="hide", full_page=False)
                    check()
                    with open(fn, 'wb') as stream:
                        stream.write(image)
                    result["shots"].append(os.path.basename(fn))
                    shot_done = True
                except PermissionError:
                    raise
                except Exception as e:
                    check()
                    print(f"WARN: Toast screenshot failed: {type(e).__name__}", file=sys.stderr)
            if result["msgs"] and not args.shot:
                break
            time.sleep(0.1)

        check()
        tail = page.evaluate("() => ({logs: window.__toastLogs || [], errs: window.__toastErr || []})")
        check()
        result["logs"] = tail.get("logs", [])
        result["errs"] = tail.get("errs", [])
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
