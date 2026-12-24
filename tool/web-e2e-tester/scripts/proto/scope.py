# -*- coding: utf-8 -*-
"""语义范围账本助手：不含项目/模块/路由类别枚举。"""
import time
from urllib.parse import urlsplit


def normalize_route(url):
    """Normalize a browser URL/hash route for exact identity comparisons."""
    value = str(url or "")
    route = value.split("#", 1)[1] if "#" in value else value
    route = route.split("?", 1)[0].rstrip("/")
    return route or "/"


def page_scope_status(page):
    # Legacy pages were explicitly registered before scope_status existed; treat them as included.
    return (page or {}).get("scope_status") or "included"


def is_jump_target(page):
    return page_scope_status(page) == "jump_target"


def find_page_for_url(pages, url, exact=True):
    route = normalize_route(url)
    matches = []
    for page in pages or []:
        canonical = page.get("canonical_url") or page.get("url") or ""
        candidate = normalize_route(canonical)
        if route == candidate or (not exact and route.startswith(candidate.rstrip("/") + "/")):
            matches.append((len(candidate), page))
    return max(matches, default=(0, None), key=lambda item: item[0])[1]


def _route_parts(url):
    """提取 SPA hash 路由或普通 path 的通用段；不解释业务含义。"""
    parsed = urlsplit(str(url or ""))
    raw = parsed.fragment or parsed.path or "/"
    return [x for x in raw.split("?")[0].split("/") if x]


def register_scope_candidate(st, url, title="", source_page="", source_ref="", evidence=None):
    """Record an undecided destination; never promotes it into traversal scope."""
    route = normalize_route(url)
    existing = find_page_for_url(st.get("pages", []), route, exact=True)
    if existing:
        if title and not existing.get("title"):
            existing["title"] = title
        return existing, False
    tail = route.rstrip("/").split("/")[-1] or "route"
    name = "待判定:" + tail[:40]
    base, suffix = name, 2
    while any(p.get("name") == name for p in st.get("pages", [])):
        name = f"{base}-{suffix}"
        suffix += 1
    page = {
        "name": name,
        "url": str(url or ""),
        "canonical_url": str(url or ""),
        "title": title or "",
        "snapshot_file": None,
        "scanned_at": None,
        "needs_scan": False,
        "scope_status": "pending",
        "scope_reason": "跨页目标由运行时发现，等待 LLM 根据用户语义范围判定",
        "scope_source": {"page": source_page, "ref": source_ref, "evidence": evidence or {}},
        "created_at": time.time(),
    }
    st.setdefault("pages", []).append(page)
    return page, True
