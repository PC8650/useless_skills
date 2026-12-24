"""Canonical test audit data shared by the HTML and offline readers."""
from collections import defaultdict
from urllib.parse import urlsplit


def route_key(url):
    """Group query variants, preserving ordinary and hash-router paths separately."""
    if not url:
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    origin = (parts.scheme + '://' + parts.netloc) if parts.scheme else ''
    origin = origin if parts.scheme in ('http', 'https', 'file') else ''
    if not origin:
        return url
    fragment = parts.fragment.split('?', 1)[0] if parts.fragment.startswith(('/', '!/')) else ''
    return origin + (parts.path or '/') + ('#' + fragment if fragment else '')


def build_audit(session_id, records, goals):
    goals = goals or []
    steps = []
    route_index = {}
    goal_steps = defaultdict(list)
    setup_steps = []
    unresolved_steps = []
    goal_ids = {g['id'] for g in goals}
    for raw in sorted(records, key=lambda r: r['seq']):
        seq, gid = raw['seq'], raw.get('gid')
        before = raw.get('url_before') or None
        after = raw.get('url_after') or None
        observed = None if after else raw.get('url') or None
        source = route_key(before)
        destination = route_key(after)
        observed_route = route_key(observed)
        element = raw.get('target_element') or ({'label': raw['element']} if raw.get('element') else None)
        page = {'before_url': before, 'after_url': after, 'observed_url': observed,
                'source_route': source, 'destination_route': destination, 'observed_route': observed_route,
                'transition': raw.get('navigation') or 'unknown', 'breadcrumb': raw.get('nav') or []}
        for role, route in (('source', source), ('destination', destination), ('observed', observed_route)):
            if route is None:
                continue
            entry = route_index.setdefault(route, {'route': route, 'source_steps': [], 'destination_steps': [], 'observed_steps': []})
            entry[role + '_steps'].append(seq)
        if gid in goal_ids:
            goal_steps[gid].append(seq)
        elif gid is None:
            setup_steps.append(seq)
        else:
            unresolved_steps.append(seq)
        step = {**raw, 'gid': gid, 'page': page, 'target_element': element,
                'evidence_paths': {key: 'res/' + raw[key] for key in ('shot', 'dump_text', 'toast_shot') if raw.get(key)}}
        steps.append(step)
    by_seq = {s['seq']: s for s in steps}
    index = []
    for goal in goals:
        gid = goal['id']
        seqs = goal_steps[gid]
        verification = [seq for seq in seqs if by_seq[seq].get('action') == 'verify']
        index.append({**goal, 'step_seqs': seqs,
                      'verify_seqs': verification,
                      'latest_verify_seq': verification[-1] if verification else None})
    return {'schema_version': '1.0', 'artifact_type': 'web_e2e_test_audit', 'session_id': session_id,
            'summary': {'steps': len(steps), 'goals': len(index),
                        **{s: sum(g.get('status') == s for g in index) for s in ('pass', 'fail', 'pending')}},
            'goals': index, 'steps': steps, 'routes': list(route_index.values()),
            'setup_step_seqs': setup_steps, 'unresolved_goal_step_seqs': unresolved_steps}
