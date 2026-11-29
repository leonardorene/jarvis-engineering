#!/usr/bin/env python3
"""v0.8 Proactive Engineering: read-only analysis of a supplied engineering snapshot.

The snapshot is plain JSON (exported from Linear/GitHub/specs by the operator or a read-only fetch). This module never calls
those systems, never changes cards, and never touches external projects. Alert de-duplication state is a local file only.
"""
import argparse
import hashlib
import json
from pathlib import Path

from efficiency import parallelism_advice

DONE = ('done',)


def _tasks(s): return {t['id']: t for t in s['tasks']}


def blocked_tasks(s):
    by = _tasks(s)
    out = []
    for t in s['tasks']:
        if t['state'] == 'done': continue
        open_deps = [d for d in t.get('depends_on', []) if d not in by or by[d]['state'] != 'done']
        if t['state'] == 'blocked' or t.get('blocked_by') or open_deps:
            out.append({'id': t['id'], 'reasons': sorted(([f"blocked_by: {b}" for b in t.get('blocked_by', [])]) + [f'pending dependency {d}' for d in open_deps]) or ['state blocked']})
    return out


def pending_dependencies(s):
    by = _tasks(s)
    return sorted({(t['id'], d) for t in s['tasks'] if t['state'] != 'done' for d in t.get('depends_on', []) if d not in by or by[d]['state'] != 'done'})


def divergences(s):
    """Disagreements between Linear, GitHub and spec states for the same task."""
    out = []
    for t in s['tasks']:
        lin, gh, sp = t.get('linear_state'), t.get('github_state'), t.get('spec_state')
        if lin == 'done' and gh in ('open', 'draft'): out.append({'id': t['id'], 'kind': 'linear_done_github_unmerged'})
        if gh == 'merged' and lin not in (None, 'done'): out.append({'id': t['id'], 'kind': 'github_merged_linear_not_done'})
        if sp == 'implemented' and gh in (None, 'closed'): out.append({'id': t['id'], 'kind': 'spec_implemented_without_github'})
        if lin == 'done' and sp == 'planned': out.append({'id': t['id'], 'kind': 'linear_done_spec_planned'})
    return out


def regressions(s, recurring_min=2):
    """ci: [{'name','status','at'}] ordered by at. Regression = pass then fail; recurring = failed at least recurring_min times."""
    by, out = {}, []
    for c in sorted(s.get('ci', []), key=lambda c: c['at']): by.setdefault(c['name'], []).append(c['status'])
    for name, st in sorted(by.items()):
        if len(st) >= 2 and st[-1] == 'fail' and 'pass' in st[:-1]: out.append({'name': name, 'kind': 'regression'})
        elif st.count('fail') >= recurring_min and st[-1] == 'fail': out.append({'name': name, 'kind': 'recurring_failure', 'failures': st.count('fail')})
    return out


def release_readiness(s):
    by, reasons = _tasks(s), []
    rel = s.get('release', {})
    for tid in rel.get('required', []):
        t = by.get(tid)
        if not t: reasons.append(f'{tid}: unknown task')
        elif t['state'] != 'done': reasons.append(f'{tid}: not done')
        elif t.get('github_state') not in ('merged', None): reasons.append(f'{tid}: change not merged')
    latest = {}
    for c in sorted(s.get('ci', []), key=lambda c: c['at']): latest[c['name']] = c['status']
    reasons += [f'ci {n}: {v}' for n, v in sorted(latest.items()) if v != 'pass']
    reasons += [f"blocked: {b['id']}" for b in blocked_tasks(s) if b['id'] in rel.get('required', [])]
    if not rel.get('required'): reasons.append('no required tasks declared')
    return {'ready': not reasons, 'reasons': reasons}


def parallel_opportunities(s):
    open_tasks = [{'id': t['id'], 'depends_on': [d for d in t.get('depends_on', []) if _tasks(s).get(d, {}).get('state') != 'done'], 'files': t.get('files', [])}
                  for t in s['tasks'] if t['state'] in ('todo', 'in_progress')]
    return parallelism_advice(open_tasks)


def next_missions(s, limit=3):
    """Unblocked todo tasks ranked by priority (1 = highest), then by how many tasks they unblock, then id."""
    blocked = {b['id'] for b in blocked_tasks(s)}
    unblocks = {}
    for t in s['tasks']:
        for d in t.get('depends_on', []): unblocks[d] = unblocks.get(d, 0) + 1
    ready = [t for t in s['tasks'] if t['state'] == 'todo' and t['id'] not in blocked]
    ranked = sorted(ready, key=lambda t: (t.get('priority', 4), -unblocks.get(t['id'], 0), t['id']))
    return [{'id': t['id'], 'priority': t.get('priority', 4), 'unblocks': unblocks.get(t['id'], 0)} for t in ranked[:limit]]


def health_report(s):
    alerts = ([{'kind': 'blocked', 'subject': b['id'], 'detail': b['reasons']} for b in blocked_tasks(s)]
              + [{'kind': 'divergence:' + d['kind'], 'subject': d['id'], 'detail': []} for d in divergences(s)]
              + [{'kind': r['kind'], 'subject': r['name'], 'detail': []} for r in regressions(s)])
    rel = release_readiness(s)
    return {'alerts': alerts, 'release': rel, 'next_missions': next_missions(s), 'parallel': parallel_opportunities(s),
            'counts': {st: sum(1 for t in s['tasks'] if t['state'] == st) for st in sorted({t['state'] for t in s['tasks']})},
            'read_only': True}


def fingerprint(alert):
    detail = json.dumps(alert.get('detail', []), sort_keys=True)
    return hashlib.sha256(f"{alert['kind']}|{alert['subject']}|{detail}".encode()).hexdigest()[:16]


def new_alerts(alerts, seen_path):
    """Return only alerts not reported before. The seen file is rewritten to the current set, so an alert that
    cleared and later reappears (or whose detail changed) is reported again."""
    p = Path(seen_path)
    seen = set(p.read_text().split()) if p.exists() else set()
    fresh, current = [], set()
    for a in alerts:
        fp = fingerprint(a)
        if fp not in seen and fp not in current: fresh.append(a)
        current.add(fp)
    p.write_text('\n'.join(sorted(current)) + ('\n' if current else ''))
    return fresh


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('snapshot'); ap.add_argument('--seen', help='local file used to suppress duplicate alerts')
    a = ap.parse_args()
    rep = health_report(json.loads(Path(a.snapshot).read_text()))
    if a.seen: rep['alerts'] = new_alerts(rep['alerts'], a.seen)
    print(json.dumps(rep, indent=2))


if __name__ == '__main__': main()
