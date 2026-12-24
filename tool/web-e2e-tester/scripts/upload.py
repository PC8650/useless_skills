#!/usr/bin/env python3
"""向当前会话页面的 el-upload 隐藏文件输入框上传本地文件（受 session_guard 白名单严格受控保护）。

用法示例：
    python scripts/upload.py --session test_sess_01 --files "/path/to/a.pdf" "/path/to/b.pdf"
    python scripts/upload.py --session test_sess_01 --files "/path/to/a.pdf" --selector ".el-dialog .el-upload__input" --nth 0
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import enc_boot  # 字符编码兼容引导（导入即生效）
from session_guard import guarded_session, record_guarded_step, require_session_page


def main():
    parser = argparse.ArgumentParser(description="Upload files to the authorized page in the current E2E session")
    parser.add_argument("--session", required=True, help="Session ID")
    parser.add_argument("--files", required=True, nargs="+", help="One or more local file paths")
    parser.add_argument("--selector", default=".el-dialog .el-upload__input", help="CSS selector for the file input")
    parser.add_argument("--nth", type=int, default=-1, help="Zero-based index of the file input to use; -1 selects all")
    parser.add_argument("--filechooser", action="store_true", help="Use the file chooser event for compatibility")
    parser.add_argument("--tab", default=None, help="Trusted tab handle, such as tab_0")
    parser.add_argument("--purpose", default="上传本地文件附件", help="Purpose of this upload for the audit log")
    args = parser.parse_args()

    # 通过 session_guard 接入受控白名单会话，禁止裸连 CDP
    with guarded_session(args.session, tab_handle=args.tab, purpose=args.purpose) as page:
        page.bring_to_front()

        uploaded_count = 0
        if args.filechooser:
            btns = page.locator('.el-dialog button:has-text("上传")')
            n = min(btns.count(), len(args.files))
            if n == 0:
                # 兜底支持非 el-dialog 容器下的上传按钮
                btns = page.locator('button:has-text("上传"), .el-upload:has-text("上传")')
                n = min(btns.count(), len(args.files))

            if n == 0:
                raise RuntimeError("No visible upload button was found")

            for i in range(n):
                require_session_page(args.session, page)
                with page.expect_filechooser() as fc_info:
                    btns.nth(i).click(timeout=3000)
                require_session_page(args.session, page)
                fc_info.value.set_files(args.files[i])
                uploaded_count += 1
                time.sleep(1)
        else:
            inputs = page.locator(args.selector)
            count = inputs.count()
            if count == 0:
                raise RuntimeError(f"No file input matched {args.selector!r}")

            targets = list(range(count)) if args.nth < 0 else [args.nth]
            files = args.files if len(args.files) >= len(targets) else (args.files + [None] * (len(targets) - len(args.files)))
            for idx, fpath in zip(targets, files):
                if fpath is None:
                    continue
                require_session_page(args.session, page)
                page.set_input_files(f"{args.selector} >> nth={idx}", [fpath])
                uploaded_count += 1
                time.sleep(1)

        # 记录审计步骤
        record_guarded_step(
            args.session,
            action="upload",
            details={
                "files": args.files,
                "selector": args.selector,
                "uploaded_count": uploaded_count,
                "mode": "filechooser" if args.filechooser else "input_files",
                "page_url": require_session_page(args.session, page),
            },
            purpose=args.purpose,
        )

        print(f"SUCCESS: Uploaded {uploaded_count} files to a trusted page and recorded the action.")


if __name__ == "__main__":
    main()
