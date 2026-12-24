# -*- coding: utf-8 -*-
"""会话关闭与磁盘清理"""
import json, os, shutil, subprocess
from .consts import SESSION_BASE_DIR
from .session import get_session_meta_file


def close_session(session_id):
    """安全回收进程与临时会话元数据"""
    meta_file = get_session_meta_file(session_id)
    if os.path.exists(meta_file):
        try:
            with open(meta_file, "r", encoding="utf-8") as f:
                meta = json.load(f)
            pid = meta.get("pid")
            if pid:
                # 优雅关闭由本会话唤起的独立浏览器进程树
                subprocess.run(f"taskkill /F /T /PID {pid}", shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
        finally:
            os.remove(meta_file)
    print(f"SUCCESS: Session [{session_id}] resource release requested.")

def get_dir_size_mb(path):
    """递归统计目录体积 (MB)，用于清理汇报"""
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total / 1024 / 1024

def cleanup_residue(session_id=None):
    """测试收尾清理：终止残留浏览器进程树，删除会话 meta 与 profile 目录并汇报释放空间。
    注意：close 只杀进程+删 meta，profile 目录会残留（单个实测可达 80~90MB），
    本命令是唯一能彻底回收磁盘的入口。
    - 指定 --session 时仅清理该会话；
    - 不指定时清理临时目录下全部残留（会终止所有未 close 的测试浏览器，慎用）。
    """
    if not os.path.isdir(SESSION_BASE_DIR):
        print("No residue: the temporary session directory does not exist.")
        return
    targets = os.listdir(SESSION_BASE_DIR)
    if session_id:
        targets = [n for n in targets if n == f"{session_id}.json" or n == f"profile_{session_id}"
                   or n == f"{session_id}.steps.jsonl" or n == f"shots_{session_id}"
                   or n == f"{session_id}.goals.json" or n == f"{session_id}.wiki.json"
                   or n == f"{session_id}.wiki_draft.json" or n == f"{session_id}.wiki_review.json"
                   or n == f"{session_id}.state.json"
                   or n == f"{session_id}.proto.json" or n == f"proto_{session_id}"]
        if not targets:
            print(f"No residue found for session [{session_id}].")
            return
    freed_mb = 0.0
    for name in targets:
        path = os.path.join(SESSION_BASE_DIR, name)
        if name.endswith(".proto.json"):
            os.remove(path)
            print(f"Removed prototype state: {name}")
        elif name.startswith("proto_") and os.path.isdir(path):
            size_mb = get_dir_size_mb(path)
            freed_mb += size_mb
            shutil.rmtree(path, ignore_errors=True)
            print(f"Removed prototype snapshots: {name} (~{size_mb:.0f} MB)")
        elif name.endswith(".json"):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    pid = json.load(f).get("pid")
                if pid:
                    subprocess.run(f"taskkill /F /T /PID {pid}", shell=True,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                pass
            os.remove(path)
            print(f"Removed session metadata: {name}")
        elif name.endswith(".steps.jsonl"):
            os.remove(path)
            print(f"Removed step log: {name}")
        elif name.endswith(".goals.json"):
            os.remove(path)
            print(f"Removed goal records: {name}")
        elif name.endswith(".wiki.json"):
            os.remove(path)
            print(f"Removed Wiki records: {name}")
        elif name.endswith(".wiki_draft.json"):
            os.remove(path)
            print(f"Removed Wiki drafts: {name}")
        elif name.endswith(".state.json"):
            os.remove(path)
            print(f"Removed runtime state: {name}")
        elif name.startswith("shots_"):
            size_mb = get_dir_size_mb(path)
            freed_mb += size_mb
            shutil.rmtree(path, ignore_errors=True)
            print(f"Removed temporary screenshots: {name} (~{size_mb:.0f} MB)")
        elif name.startswith("profile_"):
            size_mb = get_dir_size_mb(path)
            freed_mb += size_mb
            shutil.rmtree(path, ignore_errors=True)
            print(f"Removed browser profile: {name} (~{size_mb:.0f} MB)")
        else:
            shutil.rmtree(path, ignore_errors=True)
            print(f"Removed unrecognized residue: {name}")
    print(f"SUCCESS: Cleanup completed. Approximately {freed_mb:.0f} MB released.")

