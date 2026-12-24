# -*- coding: utf-8 -*-
"""
session_guard: 受白名单与审计隔离保护的会话上下文守卫。
为所有外部或扩展脚本提供合规执行基座，杜绝绕过白名单直连 CDP 的安全漏洞。
"""
from contextlib import contextmanager
import json
import os
import sys

# 确保能导入同级 dcore
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import enc_boot  # 字符编码兼容引导（导入即生效）

from dcore.browser import disconnect_session, require_authorized_page, resolve_target_page
from dcore.session import append_step, get_session_meta_file


def require_session_page(session_id, page):
    with open(get_session_meta_file(session_id), encoding="utf-8") as stream:
        return require_authorized_page(page, json.load(stream).get("prefixes", []))


@contextmanager
def guarded_session(session_id: str, tab_handle: str = None, purpose: str = ""):
    """受控会话上下文管理器：
    1. 通过 resolve_target_page 解析并连接当前受信任标签页
    2. 校验当前页面 URL 是否在 session_meta['prefixes'] 白名单内，违规立刻抛出 PermissionError
    3. yield page 供调用方安全执行页面级操作（如 set_input_files、filechooser 等）
    4. 退出上下文时自动安全释放 CDP 连接与浏览器实例

    用法示例：
        with guarded_session(session_id, purpose="上传附件") as page:
            page.set_input_files("input[type=file]", ["/path/to/file.pdf"])
    """
    p, browser, page, _, _, cdp_stop = resolve_target_page(session_id, tab_handle)
    try:
        require_session_page(session_id, page)
        yield page
    finally:
        disconnect_session(p, browser, cdp_stop)


def record_guarded_step(session_id: str, action: str, details: dict, purpose: str = ""):
    """向当前会话的 steps.jsonl 追加扩展/受控步骤记录，确保审计链路完整"""
    step_data = {
        "action": action,
        "purpose": purpose,
        "details": details,
    }
    try:
        append_step(session_id, "main", action, json.dumps(details, ensure_ascii=False), details.get("page_url", ""), purpose=purpose)
    except Exception as e:
        print(f"[session_guard] Could not record audit step: {e}", file=sys.stderr)
