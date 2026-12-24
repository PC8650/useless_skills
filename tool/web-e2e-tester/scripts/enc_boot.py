# -*- coding: utf-8 -*-
"""字符编码兼容引导（导入即生效；仅依赖标准库）：
1) 当前进程标准流（stdout/stderr/stdin）强制重置为 UTF-8，彻底解决 Windows GBK 终端与管道重定向乱码；
2) 派生子进程默认 UTF-8：设置 PYTHONUTF8=1 与 PYTHONIOENCODING=utf-8 环境变量；
3) Windows 控制台活动代码页自动切换至 65001 (UTF-8)。
"""
import io
import os
import sys

# 1. 强制重置标准流编码为 UTF-8
for _stream_name in ("stdout", "stderr", "stdin"):
    _stream = getattr(sys, _stream_name, None)
    if _stream is not None:
        try:
            if hasattr(_stream, "reconfigure"):
                _stream.reconfigure(encoding="utf-8", errors="replace")
            elif hasattr(_stream, "buffer"):
                if "w" in getattr(_stream, "mode", "") or _stream_name != "stdin":
                    setattr(sys, _stream_name, io.TextIOWrapper(_stream.buffer, encoding="utf-8", errors="replace"))
        except Exception:
            pass

# 2. 进程环境变量注入：保证子进程与下游工具链恒定使用 UTF-8
os.environ["PYTHONUTF8"] = "1"
os.environ["PYTHONIOENCODING"] = "utf-8"

# 3. Windows 控制台代码页切换至 UTF-8 (CP 65001)
if os.name == "nt":
    try:
        import ctypes
        ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        ctypes.windll.kernel32.SetConsoleCP(65001)
    except Exception:
        pass
