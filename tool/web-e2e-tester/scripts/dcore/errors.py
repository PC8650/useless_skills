"""Versioned, sanitized CLI error envelopes shared by test/proto/Wiki adapters."""
import json
import re

ERROR_PHASES = frozenset({"parse", "guard", "connect", "observe", "action", "persist", "render", "child_process", "unknown"})
_URL_RE = re.compile(r"(?i)\b(?:https?|file)://[^\s\"'<>]+")
_SECRET_RE = re.compile(r"(?i)\b(token|authorization|cookie|secret|password|passwd)\b\s*[:=]\s*(?:bearer\s+)?[^\s,;]+")


def _safe_scalar(value, limit=160):
    text = str(value or "")
    text = _URL_RE.sub("<url-redacted>", text)
    text = _SECRET_RE.sub(lambda m: m.group(1) + "=<redacted>", text)
    text = "".join(ch for ch in text if ch >= " " and ch != "\x7f")
    return text[:limit]


def sanitize_target(target):
    if not isinstance(target, dict):
        return None
    allowed = {"kind", "id", "ref", "path", "command"}
    safe = {}
    for key in allowed:
        value = target.get(key)
        if value is None:
            continue
        safe[key] = _safe_scalar(value, 240 if key == "path" else 120)
    return safe or None


def error_envelope(error, phase="unknown", target=None, hint="", detail=None):
    """Return a stable envelope; detail is opt-in caller data and always sanitized."""
    phase = phase if phase in ERROR_PHASES else "unknown"
    envelope = {"error": _safe_scalar(error or "operation_failed", 80), "phase": phase,
                "target": sanitize_target(target), "hint": _safe_scalar(hint, 240)}
    if detail:
        envelope["detail"] = _safe_scalar(detail, 500)
    return envelope


def parse_error_envelope(raw):
    """Validate an external error envelope and re-sanitize every allowed field."""
    try:
        value=json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(value,dict) or not isinstance(value.get("error"),str) or not isinstance(value.get("phase"),str):
        return None
    target=value.get("target")
    if target is not None and not isinstance(target,dict):
        return None
    if not isinstance(value.get("hint",""),str):
        return None
    detail=value.get("detail")
    if detail is not None and not isinstance(detail,str):
        return None
    if value["phase"] not in ERROR_PHASES:
        return None
    return error_envelope(value["error"],value["phase"],target,value.get("hint",""),detail)


def encode_error(error, phase="unknown", target=None, hint="", detail=None):
    return json.dumps(error_envelope(error, phase, target, hint, detail), ensure_ascii=False, separators=(",", ":"))


def emit_error(error, phase="unknown", target=None, hint="", detail=None, *, stream=None):
    import sys
    output = stream or sys.stderr
    output.write(encode_error(error, phase, target, hint, detail) + "\n")
    output.flush()
