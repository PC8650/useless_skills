# -*- coding: utf-8 -*-
"""Fail-closed URL scope matching; a prefix is an origin and a path boundary."""
import ipaddress
import os
from pathlib import Path
import re
from urllib.parse import quote, unquote, urlsplit, urlunsplit
from urllib.request import url2pathname

_DEFAULT_PORTS = {'http': 80, 'https': 443}
_HOST = re.compile(r'[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*\Z')


def _http_host(host):
    if not host or '%' in host:
        raise ValueError('Invalid host')
    if ':' in host:
        return str(ipaddress.IPv6Address(host))
    host = host.encode('idna').decode('ascii').lower()
    if not _HOST.fullmatch(host.rstrip('.')):
        raise ValueError('Invalid host')
    return host


def _path(value):
    # Decode once for comparison, never allow ambiguous separators or dot segments.
    if re.search(r'%(?![0-9a-fA-F]{2})|%(?:2f|5c|25)', value, re.I):
        raise ValueError('Ambiguous URL path')
    path = unquote(value, errors='strict') or '/'
    if '\\' in path or any(ord(ch) < 32 or ord(ch) == 127 for ch in path) or any(
            part in ('.', '..') for part in path.split('/')):
        raise ValueError('Invalid URL path')
    return path


def _parse(url, prefix=False):
    if not isinstance(url, str) or not url or url != url.strip() or '\\' in url or any(
            ord(ch) < 32 or ord(ch) == 127 for ch in url):
        raise ValueError('Invalid URL')
    parts = urlsplit(url)
    scheme = parts.scheme
    if parts.username is not None or parts.password is not None or (prefix and parts.query):
        raise ValueError('Credentials and prefix query strings are not allowed')
    path = _path(parts.path)
    fragment = _path(parts.fragment.split('?', 1)[0]) if parts.fragment else ''
    if scheme == 'file':
        if parts.netloc.lower() not in ('', 'localhost') or not path.startswith('/') or path.startswith('//'):
            raise ValueError('Only local absolute file URLs are supported')
        local = url2pathname(parts.path)
        if not os.path.isabs(local):
            raise ValueError('File path must be absolute')
        return (scheme,), path, fragment, os.path.normcase(os.path.realpath(local))
    if scheme not in _DEFAULT_PORTS or not parts.netloc or not path.startswith('/'):
        raise ValueError('Unsupported URL scheme')
    host = _http_host(parts.hostname)
    port = _DEFAULT_PORTS[scheme] if parts.port is None else parts.port
    if not port:
        raise ValueError('Invalid port')
    # Keep whether the user wrote an explicit port; omitted ports intentionally match
    # every port on the same scheme and host.
    authority = parts.netloc.rsplit('@', 1)[-1]
    had_port = (authority.startswith('[') and ']:' in authority) or (not authority.startswith('[') and ':' in authority)
    return (scheme, host, port, had_port), path, fragment, None


def normalize_prefix(value):
    """Normalize approved scopes; host-only shorthand means HTTP on its default port."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Trusted URL prefix is empty')
    value = value.strip()
    if value.startswith(('//', '\\\\')):
        raise ValueError('Network paths are not supported')
    if os.path.isabs(value) and not value.lower().startswith('file:'):
        value = Path(value).as_uri()
    elif '://' not in value and not value.lower().startswith('file:'):
        value = 'http://' + value
    origin, path, fragment, _ = _parse(value, prefix=True)
    if origin[0] == 'file':
        netloc = ''
    else:
        _, host, port, had_port = origin
        netloc = f'[{host}]' if ':' in host else host
        if had_port:
            netloc += f':{port}'
    return urlunsplit((origin[0], netloc, quote(path, safe='/:!$&()*+,;=@'), '',
                       quote(fragment, safe='/:!$&()*+,;=@')))


def _within(path, scope):
    if path == scope:
        return True
    return path.startswith(scope if scope.endswith('/') else scope + '/')


def url_matches_prefix(target_url, prefix):
    """Check an actual URL against one scope. Unrecognized or malformed inputs fail closed."""
    try:
        origin, path, fragment, local = _parse(target_url)
        scope_origin, scope, scope_fragment, scope_local = _parse(normalize_prefix(prefix), prefix=True)
        if scope_origin[0] == 'file':
            if origin != scope_origin:
                return False
        else:
            if origin[:2] != scope_origin[:2]:
                return False
            if scope_origin[3] and origin[2] != scope_origin[2]:
                return False
        if local is not None:
            path_ok = os.path.commonpath((local, scope_local)) == scope_local
        else:
            path_ok = _within(path, scope)
        return path_ok and (not scope_fragment or _within(fragment, scope_fragment))
    except (OSError, ValueError, TypeError):
        return False


def url_allowed(url, prefixes):
    return any(url_matches_prefix(url, p) for p in (prefixes or ()))


def resolve_prefixes(raw_prefixes):
    """Validate every requested scope before changing session state; preserve input order."""
    return list(dict.fromkeys(normalize_prefix(p) for p in (raw_prefixes or ())))
