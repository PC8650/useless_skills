# -*- coding: utf-8 -*-
"""
scripts/check_env.py
环境安全自检门禁：仅使用 Python 原生标准库，杜绝任何外部依赖与投毒风险。
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile

# 字符编码兼容引导（导入即生效）；enc_boot 仅依赖标准库，不破坏本脚本零外部依赖约束
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import enc_boot

SESSION_BASE_DIR = os.path.join(tempfile.gettempdir(), "agent_web_e2e_sessions")


def dir_size_mb(path):
    """递归统计目录体积 (MB)"""
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total / 1024 / 1024


def detect_session_residue():
    """检测历史测试会话残留：close 后浏览器 profile 目录仍会遗留在临时目录
    （单个实测 80~90MB），发现后可用 `driver.py cleanup` 回收磁盘。"""
    if not os.path.isdir(SESSION_BASE_DIR):
        return {"exists": False, "size_mb": 0, "profiles": 0}
    profiles = [n for n in os.listdir(SESSION_BASE_DIR) if n.startswith("profile_")]
    return {
        "exists": True,
        "size_mb": round(dir_size_mb(SESSION_BASE_DIR), 1),
        "profiles": len(profiles),
    }


def detect_local_browsers():
    """检测本地默认路径下的 Edge 与 Chrome（跨平台：Windows / macOS / Linux）"""
    search_paths = {
        "edge": [
            # Windows
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
            # macOS
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            # Linux
            "/usr/bin/microsoft-edge",
            "/usr/bin/microsoft-edge-stable",
            "/opt/microsoft/msedge/microsoft-edge",
            "/snap/bin/microsoft-edge",
        ],
        "chrome": [
            # Windows
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
            # macOS
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            # Linux
            "/usr/bin/google-chrome",
            "/usr/bin/google-chrome-stable",
            "/opt/google/chrome/chrome",
            "/snap/bin/chromium",
        ]
    }
    detected = {}
    for browser_name, candidates in search_paths.items():
        detected[browser_name] = next((p for p in candidates if os.path.isfile(p)), None)
    return detected


def main():
    py_version = sys.version_info
    python_compatible = (py_version.major == 3 and py_version.minor >= 8)

    # 安全探测 playwright 模块是否存在，不触发网络拉取
    try:
        spec = importlib.util.find_spec("playwright")
        playwright_installed = spec is not None
    except Exception:
        playwright_installed = False

    status = {
        "status": "READY" if (python_compatible and playwright_installed) else "NEED_ATTENTION",
        "python": {
            "version": f"{py_version.major}.{py_version.minor}.{py_version.micro}",
            "compatible": python_compatible,
            "executable": sys.executable
        },
        "playwright_installed": playwright_installed,
        "pip_available": shutil.which("pip") is not None,
        "detected_browsers": detect_local_browsers(),
        "session_residue": detect_session_residue()
    }

    # 输出结构化 JSON 供 Agent 严格按照规约判断
    print(json.dumps(status, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
