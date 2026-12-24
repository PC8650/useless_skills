"""Session-scoped Wiki review consistency gate; only index summaries are inspected."""
import hashlib
import json
import os
import tempfile
from pathlib import Path

_WIKI_ROOT = Path(os.environ.get("WEB_E2E_WIKI_ROOT", str(Path(__file__).resolve().parent.parent / "wiki")))
INDEX_JSON = str(_WIKI_ROOT / "index.json")
SESSION_BASE_DIR = os.environ.get("WEB_E2E_SESSION_BASE_DIR", os.path.join(tempfile.gettempdir(), "agent_web_e2e_sessions"))
import time


def _load_index(path):
    if not os.path.isfile(path):
        raise RuntimeError("Wiki index is missing; run review/index before persistent writes.")
    with open(path, encoding="utf-8") as stream:
        index = json.load(stream)
    if not isinstance(index, dict) or not isinstance(index.get("tech"), list) or not isinstance(index.get("projects"), dict):
        raise RuntimeError("Wiki index is malformed.")
    semantic = {"schema_version": index.get("schema_version"), "tech": index["tech"], "projects": index["projects"]}
    digest = hashlib.sha256(json.dumps(semantic, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return index, digest


def _cards(index):
    return list(index["tech"]) + [card for group in index["projects"].values() for card in group]


def _receipt_path(session_id, session_dir):
    return os.path.join(session_dir, session_id + ".wiki_review.json")


def candidate_summaries(index_path, project, keywords, slugify, limit=30):
    index, fingerprint = _load_index(index_path)
    terms = [str(term).strip().lower() for term in keywords if str(term).strip()]
    if not terms:
        raise ValueError("Provide specific review search terms.")
    candidates = []
    project_key = slugify(project) if project else None
    entries = [("technical", None, card) for card in index["tech"]]
    entries += [("business", owner, card) for owner, group in index["projects"].items() for card in group]
    for domain, owner, card in entries:
        hay = " ".join(str(value) for value in (card.get("name", ""), card.get("symptom", ""), card.get("target", ""),
                       card.get("keywords", []), card.get("tags", []), card.get("category", ""), card.get("path", ""),
                       card.get("system", ""), card.get("framework", ""), card.get("search_text", ""))).lower()
        contextual = domain == "business" and project_key is not None and slugify(owner) == project_key
        score = sum(min(hay.count(term), 3) for term in terms) + (2 if contextual else 0)
        if score <= 0:
            continue
        candidates.append({"rel": card.get("rel") or card.get("path", ""), "title": card.get("name", ""),
                           "domain": domain, "project": owner, "category": card.get("category", ""),
                           "symptom": card.get("symptom", ""), "target": card.get("target", ""),
                           "framework": card.get("framework", ""), "system": card.get("system", ""),
                           "lifecycle": card.get("lifecycle", ""), "deprecated": bool(card.get("deprecated")),
                           "confidence": card.get("confidence", 0.9), "verification_count": card.get("verification_count", 0),
                           "score": score, "plausible": score >= 2 or contextual, "body_reviewed": False})
    candidates.sort(key=lambda item: (-item["score"], item["rel"]))
    return {"schema_version": 1, "index_fingerprint": fingerprint, "project": project, "terms": terms,
            "searched_domains": ["technical", "business"], "candidates": candidates[:limit],
            "truncated": len(candidates) > limit}


def record_review(index_path, session_dir, session_id, searches, candidates, outcome,
                  classification, rationale, evidence, update_target=None):
    if outcome not in ("new", "update") or classification not in ("technical", "business"):
        raise ValueError("Review requires an explicit new/update disposition and technical/business classification.")
    index, fingerprint = _load_index(index_path)
    all_cards = _cards(index)
    if not isinstance(searches, list) or not {item.get("domain") for item in searches if isinstance(item, dict)} >= {"technical", "business"}:
        raise ValueError("Review both technical and business index domains.")
    if not isinstance(candidates, list) or not isinstance(rationale, str) or not rationale.strip() or not isinstance(evidence, str) or not evidence.strip():
        raise ValueError("Record candidate comparison, rationale, and observed reusable evidence.")
    if outcome == "update":
        matches = [card for card in all_cards if card.get("rel") == update_target]
        if len(matches) != 1:
            raise ValueError("Update target must exactly match one current index path.")
        scope = matches[0].get("scope") or ("technical" if matches[0].get("type") == "tech" else "business")
        if scope != classification or not any(isinstance(item, dict) and item.get("rel") == update_target and item.get("body_reviewed") for item in candidates):
            raise ValueError("Update requires matching classification and reviewed body for the exact target.")
    elif update_target:
        raise ValueError("A new disposition cannot include an update target.")
    elif any(isinstance(item, dict) and item.get("plausible") and not item.get("body_reviewed") for item in candidates):
        raise ValueError("Review every plausible candidate body before choosing new.")
    receipt = {"schema_version": 1, "session_id": session_id, "reviewed_at": time.time(),
               "index_fingerprint": fingerprint, "searches": searches, "candidates": candidates,
               "outcome": outcome, "classification": classification, "rationale": rationale.strip(),
               "reusable_evidence": evidence.strip(), "update_target": update_target}
    os.makedirs(session_dir, exist_ok=True)
    path = _receipt_path(session_id, session_dir)
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as stream:
        json.dump(receipt, stream, ensure_ascii=False, indent=2)
    os.replace(temp, path)
    return receipt


def indexed_candidate_body(index_path, wiki_root, rel_path):
    """Read one exact current-index candidate body and return it with its metadata summary."""
    index, fingerprint = _load_index(index_path)
    matches = [card for card in _cards(index) if card.get("rel") == rel_path]
    if len(matches) != 1:
        raise ValueError("Candidate path must match exactly one current index entry.")
    root = os.path.realpath(wiki_root)
    target = os.path.realpath(os.path.join(root, rel_path.replace("/", os.sep)))
    if os.path.commonpath((root, target)) != root or not os.path.isfile(target):
        raise ValueError("Candidate is not a readable indexed card.")
    with open(target, encoding="utf-8") as stream:
        body = stream.read()
    return {"rel": rel_path, "index_fingerprint": fingerprint, "metadata": matches[0], "body": body}


def validate_review(index_path, session_dir, session_id, decision, target_rel, classification,
                    searches=None, candidates=None, rationale=None, evidence=None):
    try:
        with open(_receipt_path(session_id, session_dir), encoding="utf-8") as stream:
            receipt = json.load(stream)
    except (OSError, ValueError):
        raise ValueError("Wiki write blocked: create a current index review decision first.") from None
    index, fingerprint = _load_index(index_path)
    if receipt.get("schema_version") != 1 or receipt.get("session_id") != session_id or receipt.get("index_fingerprint") != fingerprint:
        raise ValueError("Wiki write blocked: review receipt is invalid, belongs to another session, or has a stale index.")
    if receipt.get("outcome") != decision or receipt.get("classification") != classification:
        raise ValueError("Wiki write blocked: disposition or technical/business classification does not match the review.")
    stored_searches = receipt.get("searches")
    stored_candidates = receipt.get("candidates")
    if (not isinstance(stored_searches, list) or
            {item.get("domain") for item in stored_searches if isinstance(item, dict)} < {"technical", "business"} or
            any(not isinstance(item.get("terms"), list) or not item["terms"] for item in stored_searches if isinstance(item, dict))):
        raise ValueError("Wiki write blocked: searches must cover both technical and business domains.")
    if not isinstance(stored_candidates, list):
        raise ValueError("Wiki write blocked: candidate comparison is malformed.")
    indexed = {card.get("rel"): card for card in _cards(index) if isinstance(card.get("rel"), str)}
    for candidate in stored_candidates:
        if (not isinstance(candidate, dict) or candidate.get("rel") not in indexed or
                candidate.get("domain") not in ("technical", "business")):
            raise ValueError("Wiki write blocked: candidate is not a current indexed entry.")
        card = indexed[candidate["rel"]]
        actual_domain = card.get("scope") or ("technical" if card.get("type") == "tech" else "business")
        if candidate["domain"] != actual_domain:
            raise ValueError("Wiki write blocked: candidate domain does not match the current index.")
    if decision == "update":
        matches = [card for card in _cards(index) if card.get("rel") == target_rel]
        reviewed = [item for item in stored_candidates if item.get("rel") == target_rel and item.get("body_reviewed")]
        if receipt.get("update_target") != target_rel or not isinstance(target_rel, str) or len(matches) != 1 or not reviewed:
            raise ValueError("Wiki update blocked: provide the exact reviewed index target.")
        actual_scope = matches[0].get("scope") or ("technical" if matches[0].get("type") == "tech" else "business")
        if actual_scope != classification or reviewed[0].get("domain") != classification:
            raise ValueError("Wiki update blocked: classification does not match the reviewed target scope.")
    elif decision == "new":
        if target_rel or receipt.get("update_target"):
            raise ValueError("Wiki create blocked: a new disposition cannot include an update target.")
        if any(item.get("plausible") and not item.get("body_reviewed") for item in stored_candidates):
            raise ValueError("Review every plausible candidate body before choosing new.")
    else:
        raise ValueError("Wiki write blocked: unknown review disposition.")
    if receipt.get("update_target") != (target_rel if decision == "update" else None):
        raise ValueError("Wiki write blocked: update target does not match the saved decision.")
    for key, supplied in (("searches", searches), ("candidates", candidates), ("rationale", rationale), ("reusable_evidence", evidence)):
        if supplied is not None and supplied != receipt.get(key):
            raise ValueError("Wiki write blocked: supplied review fields differ from the saved decision.")
    if (not isinstance(receipt.get("rationale"), str) or not receipt["rationale"].strip() or
            not isinstance(receipt.get("reusable_evidence"), str) or not receipt["reusable_evidence"].strip()):
        raise ValueError("Wiki write blocked: rationale and reusable evidence are required.")
    return receipt
