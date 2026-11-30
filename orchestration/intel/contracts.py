"""Normalized engineering-intelligence contracts (pure functions, no I/O).

Raw Linear and GitHub payloads become plain dicts here. Missing data stays explicit
(`None`, `relations_known: False`, CI `unknown`) and is never defaulted to a favourable value.
"""
import hashlib
import json
import re

STATE_TYPES = ('triage', 'backlog', 'unstarted', 'started', 'completed', 'canceled')
CI_STATES = ('success', 'failure', 'pending', 'none', 'unknown')
ID_RE = re.compile(r'\b([A-Za-z][A-Za-z0-9]{1,9}-\d+)\b')
ISSUE_ID_RE = re.compile(r'[A-Z][A-Z0-9]{1,9}-\d+')  # canonical (normalized, upper-case) issue id
# Explicit implementation link: a closing keyword at the START of a body line, then one or more ids ("Closes SNL-1, SNL-2").
# Line-anchored so prose such as "Does not fix SNL-12" or "Does not implement SNL-12" never links.
_CLOSES_RE = re.compile(r'^[ \t>*\-+]*(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b[ \t]*:?[ \t]*((?:[A-Za-z][A-Za-z0-9]{1,9}-\d+\b[ \t]*(?:,|and)?[ \t]*)+)',
                        re.I | re.M)
_TAG_RE = re.compile(r'<issue\b[^>]*?label="([^"]+)"[^>]*?/?>(?:\s*</issue>)?')
_LINK_RE = re.compile(r'\[([^\]]+)\]\(<?(https?://[^)>\s]+)>?\)')
_HEADING_RE = re.compile(r'^\s{0,3}#{1,6}\s*(.*?)\s*#*\s*$')
_BULLET_RE = re.compile(r'^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(.*\S)\s*$')
_GWT_START = re.compile(r'^\s*(?:[-*+]\s*)?\**(given|dado)\b', re.I)
_GWT_CONT = re.compile(r'^\s*(?:[-*+]\s*)?\**(when|then|and|quando|ent[aã]o|e)\b', re.I)
_AC_HEAD = re.compile(r'^(acceptance(\s+criteria)?|crit[eé]rios?\s+de\s+aceite)\b', re.I)
_SCOPE_HEAD = re.compile(r'^(scope|escopo|affected\s+(areas|files))\b', re.I)
_REPO_HEAD = re.compile(r'^(repos?|repositor(y|ies)|reposit[oó]rios?)\b', re.I)
_PATH_RE = re.compile(r'`([\w.\-]+(?:/[\w.\-*]+)+/?)`')


def clean_text(text):
    return _TAG_RE.sub(lambda m: m.group(1), text or '')


def _sections(text, head):
    """Bullet lines under each heading matching `head`, until the next heading."""
    out, active = [], False
    for line in (text or '').splitlines():
        h = _HEADING_RE.match(line)
        if h and line.lstrip().startswith('#'):
            active = bool(head.match(h.group(1).strip('*_: ')))
            continue
        if active:
            b = _BULLET_RE.match(line)
            if b: out.append(b.group(1).strip())
    return out


def extract_acceptance(text):
    """Bullets under an acceptance heading plus Given/When/Then (Dado/Quando/Então) scenarios; order kept, duplicates dropped."""
    items, current = _sections(text, _AC_HEAD), None
    scenarios = []
    for line in (text or '').splitlines():
        if _GWT_START.match(line):
            current = [line.strip(' -*+')]
            scenarios.append(current)
        elif current is not None and _GWT_CONT.match(line): current.append(line.strip(' -*+'))
        else: current = None
    items += [' '.join(s) for s in scenarios]
    return list(dict.fromkeys(i for i in items if i))


def extract_scope(text):
    """Declared scope bullets plus backticked path-like tokens, lower-cased without trailing slash."""
    raw = [s.strip('`* ') for s in _sections(text, _SCOPE_HEAD)] + _PATH_RE.findall(text or '')
    return sorted({s.lower().rstrip('/') for s in raw if s})


def extract_repos(text, labels=(), label_repos=None):
    repos = [s.strip('`* ').lower() for s in _sections(text, _REPO_HEAD)]
    repos += [l.split(':', 1)[1].strip().lower() for l in labels if l.lower().startswith('repo:')]
    repos += [(label_repos or {})[l] for l in labels if l in (label_repos or {})]
    return sorted(set(repos))


def extract_specs(text):
    """Links to Linear documents or to files named spec/specification are spec references."""
    found = {}
    for title, url in _LINK_RE.findall(text or ''):
        if '/document/' in url or re.search(r'\bspec', title, re.I): found[url] = title
    return [{'title': t, 'url': u} for u, t in sorted(found.items())]


def normalize_issue(raw, label_repos=None):
    """Linear issue (MCP `list_issues`/`get_issue` shape) -> normalized issue.

    `relations_known` is False when the payload carries no `relations`: an unfetched relation list
    is not evidence that the issue has no blockers.
    """
    iid = raw['id']
    desc = clean_text(raw.get('description'))
    state = raw.get('statusType') if raw.get('statusType') in STATE_TYPES else None
    pr = raw.get('priority')
    priority = pr.get('value') if isinstance(pr, dict) else pr
    rel = raw.get('relations')
    labels = sorted(raw.get('labels') or [])
    return {
        'id': iid, 'title': raw.get('title') or '', 'url': raw.get('url'),
        'state': raw.get('status'), 'state_type': state,
        'priority': priority if isinstance(priority, int) and 0 <= priority <= 4 else None,
        'labels': labels, 'assignee': raw.get('assignee'), 'parent': raw.get('parentId'),
        'description_present': bool(desc.strip()),
        'description_truncated': 'truncated, use `get_issue`' in (raw.get('description') or ''),
        'relations_known': isinstance(rel, dict),
        'blocked_by': sorted({r['id'] for r in (rel or {}).get('blockedBy', [])}),
        'blocks': sorted({r['id'] for r in (rel or {}).get('blocks', [])}),
        'related': sorted({r['id'] for r in (rel or {}).get('relatedTo', [])}),
        'mentions': sorted({m.upper() for m in ID_RE.findall(desc)} - {iid.upper()}),
        'specs': extract_specs(raw.get('description') or ''),
        'acceptance_criteria': extract_acceptance(desc),
        'scope': extract_scope(desc),
        'repos': extract_repos(desc, labels, label_repos),
        'text': f"{raw.get('title') or ''}\n{desc}",
        'source_ref': raw.get('url') or f'linear:{iid}',
    }


def ci_state(rollup):
    """GitHub `statusCheckRollup` -> success / failure / pending / none (present, empty) / unknown (absent)."""
    if rollup is None: return 'unknown'
    if not rollup: return 'none'
    states = []
    for c in rollup:
        v = (c.get('conclusion') or c.get('state') or c.get('status') or '').upper()
        if v in ('SUCCESS', 'NEUTRAL', 'SKIPPED'): states.append('success')
        elif v in ('FAILURE', 'ERROR', 'TIMED_OUT', 'CANCELLED', 'STARTUP_FAILURE', 'ACTION_REQUIRED'): states.append('failure')
        else: states.append('pending')
    return 'failure' if 'failure' in states else 'pending' if 'pending' in states else 'success'


def merge_commit(raw):
    """`mergeCommit.oid` of a merged PR, or None. Kept verbatim (only lowercased); readiness validates it as a full SHA."""
    oid = (raw.get('mergeCommit') or {}).get('oid') if isinstance(raw.get('mergeCommit'), dict) else None
    return oid.lower() if isinstance(oid, str) and oid else None


def closes_refs(body):
    """Issue ids a PR body explicitly closes (`Closes/Fixes/Resolves <ID>` at line start). Title, branch and casual mentions are
    discovery hints (`issue_refs`), never implementation evidence."""
    return sorted({m.upper() for g in _CLOSES_RE.findall(body or '') for m in ID_RE.findall(g)})


def normalize_pr(raw, repo):
    """`gh pr list --json ...` entry -> normalized pull request."""
    state = (raw.get('state') or '').lower()
    text = ' '.join(str(raw.get(k) or '') for k in ('title', 'headRefName', 'body'))
    return {'repo': repo, 'number': raw['number'], 'title': raw.get('title') or '', 'url': raw.get('url'),
            'state': state if state in ('open', 'closed', 'merged') else 'unknown',
            'draft': bool(raw.get('isDraft')), 'branch': raw.get('headRefName'),
            'issue_refs': sorted({m.upper() for m in ID_RE.findall(text)}),
            'closes': closes_refs(raw.get('body') if isinstance(raw.get('body'), str) else ''),
            'ci': ci_state(raw.get('statusCheckRollup')), 'merge_commit': merge_commit(raw),
            'source_ref': raw.get('url') or f'github:{repo}#{raw["number"]}'}


def normalize_execution(rec):
    """Existing execution handoff record -> evidence summary (complete means the execution contract closed, nothing more)."""
    tests = rec.get('tests', [])
    return {'task_id': rec['task']['id'], 'state': rec['state'], 'complete': rec['state'] == 'complete',
            'tests_required_unmet': [t['id'] for t in tests if t['required'] and t['status'] not in ('passed', 'waived', 'not_applicable')],
            'quality_profile': rec.get('quality_profile'), 'source_ref': rec['task']['source_ref']}


def snapshot_digest(snapshot):
    """Deterministic sha256 of the snapshot content (canonical JSON: sorted keys, no whitespace, UTF-8). Survives a JSON
    round-trip, so the analysis can carry the digest of the exact snapshot it consumed and a later consumer can re-check it."""
    canon = json.dumps(snapshot, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)
    return 'sha256:' + hashlib.sha256(canon.encode('utf-8')).hexdigest()


def build_snapshot(issues, prs=(), executions=(), repositories=None, sources=None, label_repos=None, acquired_at=None):
    """Combine raw inputs into one normalized snapshot. `repositories`: {name: {'available': bool|None, 'path': str|None}}."""
    return {'schema_version': '1.0', 'acquired_at': acquired_at, 'sources': sources or {},
            'issues': sorted((normalize_issue(i, label_repos) for i in issues), key=lambda i: i['id']),
            'pull_requests': sorted(prs, key=lambda p: (p['repo'], p['number'])),
            'executions': [normalize_execution(e) for e in executions],
            'repositories': repositories or {}}
