# -*- coding: utf-8 -*-
"""会话元数据/步骤记录/目标树/状态存储"""
import json, os, socket, time
from .consts import API_BODY_INLINE_LIMIT, API_BODY_PREVIEW, SESSION_BASE_DIR


def find_free_port():
    """向操作系统申请一个当前未被占用的空闲端口，彻底解决并发端口碰撞"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('', 0))
        return s.getsockname()[1]

def get_session_meta_file(session_id):
    return os.path.join(SESSION_BASE_DIR, f"{session_id}.json")

def get_steps_file(session_id):
    """步骤记录文件 (JSONL)，作为报告生成的 Reference 数据源"""
    return os.path.join(SESSION_BASE_DIR, f"{session_id}.steps.jsonl")

def _last_step_line(stream):
    """Return (byte offset, last nonblank line) without scanning the session history."""
    end = stream.seek(0, os.SEEK_END)
    suffix = b""
    width = 4096
    while end:
        start = max(0, end - width)
        width *= 2
        stream.seek(start)
        suffix = stream.read(end - start) + suffix
        data = suffix.rstrip(b"\r\n \t")
        split = data.rfind(b"\n")
        if data and (split >= 0 or start == 0):
            return start + split + 1, data[split + 1:]
        end = start
    return 0, b""


def _apply_step_fields(session_id, seq, record, fields):
    for k in ("apis", "apis_direct", "apis_indirect"):
        if fields.get(k):
            fields[k] = spill_oversize_apis(session_id, seq, fields[k])
    record.update(fields)
    return (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")


def patch_step(session_id, seq, **fields):
    """Update an evidence record; the ordinary latest-step path only touches the tail."""
    steps_file = get_steps_file(session_id)
    if not os.path.exists(steps_file):
        return
    with open(steps_file, "r+b") as f:
        offset, line = _last_step_line(f)
        record = json.loads(line) if line else {}
        if record.get("seq") == seq:
            payload = _apply_step_fields(session_id, seq, record, fields)
            f.seek(offset)
            f.write(payload)
            f.truncate()
            return
        # Older records are rare; preserve untouched lines byte for byte.
        f.seek(0)
        lines = f.readlines()
        for index, old in enumerate(lines):
            if not old.strip():
                continue
            record = json.loads(old)
            if record.get("seq") == seq:
                lines[index] = _apply_step_fields(session_id, seq, record, fields)
                f.seek(0)
                f.writelines(lines)
                f.truncate()
                break

def find_last_verify_seq(session_id, gid):
    """查找该目标最近的 verify 步骤 seq；重复校验时复用记录（patch）而非追加，防重试重复。"""
    steps_file = get_steps_file(session_id)
    if not os.path.exists(steps_file):
        return None
    seq = None
    with open(steps_file, "r", encoding="utf-8") as f:
        for l in f:
            l = l.strip()
            if not l:
                continue
            try:
                rec = json.loads(l)
            except Exception:
                continue
            if rec.get("action") == "verify" and rec.get("gid") == gid:
                seq = rec.get("seq")
    return seq

def get_state_file(session_id):
    """会话运行时状态文件 (JSON)：当前目标栈、页面导航面包屑等。
    由 nav / goal / verify 命令维护，dump / act / js 自动读取并随步骤落盘。"""
    return os.path.join(SESSION_BASE_DIR, f"{session_id}.state.json")

def load_state(session_id):
    """读取会话运行时状态，不存在则返回默认结构"""
    state_file = get_state_file(session_id)
    if os.path.exists(state_file):
        try:
            with open(state_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"current_gid": None, "nav": []}

def save_state(session_id, state):
    with open(get_state_file(session_id), "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def get_current_goal(session_id):
    """倒查当前生效的测试目标：取最后一个已登记且未完结的目标。
    供 dump/act/js 等操作自动归属到目标层级，无需每次显式 --under-gid。"""
    goals = load_goals(session_id)
    state = load_state(session_id)
    gid = state.get("current_gid")
    if gid:
        return next((g for g in goals if g["id"] == gid), None)
    # An explicit null means the previous top-level goal is closed.
    return None

def get_shots_dir(session_id):
    """证据截图临时目录，报告生成时复制到 report/res/"""
    return os.path.join(SESSION_BASE_DIR, f"shots_{session_id}")

def get_goals_file(session_id):
    """测试目标与预期落盘文件 (JSON)，测试结束后随 cleanup 清除"""
    return os.path.join(SESSION_BASE_DIR, f"{session_id}.goals.json")

def load_goals(session_id):
    """读取测试目标列表，不存在则返回空列表"""
    goals_file = get_goals_file(session_id)
    if os.path.exists(goals_file):
        try:
            with open(goals_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []

def save_goals(session_id, goals):
    """将测试目标列表落盘到 goals.json"""
    with open(get_goals_file(session_id), "w", encoding="utf-8") as f:
        json.dump(goals, f, ensure_ascii=False, indent=2)

def add_goal(session_id, title, expected, url="", parent_gid=None):
    """新增一条测试目标/预期，返回其编号。
    parent_gid: 父目标编号（临时子目标/试错目标挂到对应父目标下，形成层级）。
    新目标自动成为当前生效目标，后续操作默认归属其下。"""
    goals = load_goals(session_id)
    # 幂等保护：同 title+expected 的目标已存在则复用（防命令重试导致目标重复登记）
    if parent_gid is not None and not any(g["id"] == parent_gid for g in goals):
        raise ValueError(f"Parent goal #{parent_gid} does not exist")
    for g in goals:
        if g.get("title") == title and g.get("expected") == expected and g.get("parent_gid") == parent_gid:
            state = load_state(session_id)
            state["current_gid"] = g["id"]
            save_state(session_id, state)
            print(f"SUCCESS: Reusing existing goal #{g['id']}: {title}")
            return g["id"]
    gid = len(goals) + 1
    goals.append({
        "id": gid,
        "title": title,
        "expected": expected,
        "status": "pending",  # pending / pass / fail
        "actual": "",
        "bug": False,
        "parent_gid": parent_gid,
    })
    save_goals(session_id, goals)
    # 新目标成为当前生效目标：后续操作自动归属其下（层级树依据）
    state = load_state(session_id)
    state["current_gid"] = gid
    save_state(session_id, state)
    depth_label = f"(子目标, 挂在 #{parent_gid} 下)" if parent_gid else "(顶层目标)"
    append_step(session_id, "main", "goal", f"登记测试目标 #{gid}: {title} {depth_label}", url,
                purpose=expected or "", gid=gid, nav=load_state(session_id).get("nav") or [])
    return gid

def verify_goal(session_id, gid, passed, actual="", url=""):
    """标记某条测试目标为 pass/fail。fail 记为 bug。完结后自动切回父目标。"""
    goals = load_goals(session_id)
    if not goals:
        raise RuntimeError(f"Session [{session_id}] has no goals. Register one with goal first.")
    target = next((g for g in goals if g["id"] == gid), None)
    if not target:
        raise ValueError(f"Goal #{gid} does not exist. Valid IDs: {[g['id'] for g in goals]}")
    target["status"] = "pass" if passed else "fail"
    target["actual"] = actual
    target["bug"] = not passed
    save_goals(session_id, goals)
    status = "通过" if passed else "失败(BUG)"
    append_step(session_id, "main", "verify", f"校验目标 #{gid}: {status} - {actual}", url,
                purpose=actual or f"校验目标 #{gid}", gid=gid, nav=load_state(session_id).get("nav") or [])
    # 目标完结：当前生效目标切回其父目标（若无父则置空）
    state = load_state(session_id)
    if state.get("current_gid") == gid:
        state["current_gid"] = target.get("parent_gid")
        save_state(session_id, state)
    return target

def spill_oversize_apis(session_id, seq, apis):
    """接口响应体/请求体超阈值时落盘为独立证据文件（完整记录，不截断），
    记录内替换为预览 + 文件引用（api_body_file / req_body_file）。
    原地修改并返回 apis 列表。"""
    if not apis:
        return apis
    for i, a in enumerate(apis):
        if not isinstance(a, dict):
            continue
        body = a.get("response") or ""
        if len(body) > API_BODY_INLINE_LIMIT:
            fname = save_api_body(session_id, seq, "resp", i, body)
            if fname:
                a["response"] = body[:API_BODY_PREVIEW] + f"\n...(完整内容已存档: {fname})"
                a["api_body_file"] = fname
        post = a.get("params") or ""
        if len(post) > API_BODY_INLINE_LIMIT:
            fname = save_api_body(session_id, seq, "req", i, post)
            if fname:
                a["params"] = post[:API_BODY_PREVIEW] + f"\n...(完整内容已存档: {fname})"
                a["req_body_file"] = fname
    return apis

def append_step(session_id, branch, action, detail, url="", shot=None, apis=None,
                purpose="", nav=None, gid=None, element="", apis_direct=None, apis_indirect=None,
                extra=None):
    """追加一条步骤记录到 JSONL，供 report.py 生成报告。
    purpose: 本步骤的目的说明（--purpose），报告按目标层级展示；
    nav:     当前页面导航面包屑（如 [菜单A, 菜单A1, 页面C]），单独一列；
    gid:     本步骤归属的测试目标编号（层级树依据）；
    element: 操作目标元素的可读描述（如「查询」按钮），审计可读；
    apis_direct:   点击直接触发的接口（click 后短窗内到达）；
    apis_indirect: 次生接口——元素被操作时不直接调用接口，而是触发加载/跳转/刷新新 DOM，
                  在新 DOM 加载过程中调用的接口（如局部弹窗、懒加载区块、页面跳转后的接口）；
    extra:   可扩展字段字典（如 pending_api/toast/shot_skipped），空值不写入。"""
    steps_file = get_steps_file(session_id)
    seq = 1
    if os.path.exists(steps_file):
        with open(steps_file, "rb") as f:
            _, line = _last_step_line(f)
        if line:
            seq = int(json.loads(line)["seq"]) + 1
    record = {
        "ts": time.time(),
        "seq": seq,
        "branch": branch or "main",
        "action": action,
        "detail": detail,
        "url": url,
    }
    if purpose:
        record["purpose"] = purpose
    if nav:
        record["nav"] = nav
    if gid is not None:
        record["gid"] = gid
    if element:
        record["element"] = element
    if shot:
        record["shot"] = shot
    if apis:
        record["apis"] = spill_oversize_apis(session_id, seq, apis)
    if apis_direct:
        record["apis_direct"] = spill_oversize_apis(session_id, seq, apis_direct)
    if apis_indirect:
        record["apis_indirect"] = spill_oversize_apis(session_id, seq, apis_indirect)
    if extra:
        for _k, _v in extra.items():
            if _v not in (None, "", [], {}):
                record[_k] = _v
    with open(steps_file, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return seq

def save_api_body(session_id, seq, kind, idx, content):
    """超长接口响应体/请求体落盘为独立证据文件（完整记录，不截断）。
    kind: 'resp'（响应体）| 'req'（请求体）；idx: 该步骤内接口序号。
    返回存档文件名（相对 res/），失败返回 None。"""
    shots_dir = get_shots_dir(session_id)
    os.makedirs(shots_dir, exist_ok=True)
    fname = f"api_{seq:04d}_{idx:02d}_{kind}.txt"
    try:
        with open(os.path.join(shots_dir, fname), "w", encoding="utf-8") as f:
            f.write(content or "")
        return fname
    except Exception:
        return None


def query_captured_apis(session_id, last=None, filter_kw=None):
    """回查历史步骤中已捕获的接口（读 steps.jsonl，不注入、不新建步骤）。

    - filter_kw: 在 method/url/params/response/purpose 中做不区分大小写的包含匹配
    - last:      过滤后只返回最近 N 条（缺省全部，按调用时间正序）
    返回: [{"seq","purpose","ts","method","url","status","params","response"}, ...]
    """
    steps_file = get_steps_file(session_id)
    if not os.path.exists(steps_file):
        return []
    rows = []
    with open(steps_file, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                j = json.loads(line)
            except Exception:
                continue
            for a in (j.get("apis") or []):
                rows.append({
                    "seq": j.get("seq"),
                    "purpose": j.get("purpose") or "",
                    "ts": j.get("ts"),
                    "method": a.get("method", "?"),
                    "url": a.get("url", ""),
                    "status": a.get("status", "?"),
                    "params": a.get("params") or "",
                    "response": a.get("response") or "",
                })
    if filter_kw:
        kw = filter_kw.lower()
        rows = [r for r in rows if kw in (r["method"] + " " + r["url"] + " " + r["params"] + " " + r["response"] + " " + r["purpose"]).lower()]
    if last and last > 0:
        rows = rows[-last:]
    return rows
