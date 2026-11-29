#!/usr/bin/env python3
"""v0.8 Proactive Engineering: read-only health report layered on the v0.5 analysis (`intel.pipeline.analyze`).

Readiness, dependency graph, reconciliation and prioritization are taken from v0.5, not recomputed. Added here: CI regression
detection, release readiness, parallel opportunities, alert de-duplication and a recommendation summary. No Linear/GitHub calls,
no card changes; the de-dup file is local.
"""
import argparse
import hashlib
import json
from pathlib import Path

from efficiency import parallelism_advice
from validate import ROOT


def blocked(analysis):
    return [{'id': r['id'], 'reasons': sorted(x['code'] for x in r['reasons'])} for r in analysis['readiness'] if r['status'] == 'blocked']


def regressions(ci, recurring_min=2):
    """ci: [{'name','status','at'}]. Regression = pass then latest fail; recurring = failed >= recurring_min times, latest fail."""
    by, out = {}, []
    for c in sorted(ci, key=lambda c: c['at']): by.setdefault(c['name'], []).append(c['status'])
    for name, st in sorted(by.items()):
        if len(st) >= 2 and st[-1] == 'fail' and 'pass' in st[:-1]: out.append({'name': name, 'kind': 'regression'})
        elif st.count('fail') >= recurring_min and st[-1] == 'fail': out.append({'name': name, 'kind': 'recurring_failure', 'failures': st.count('fail')})
    return out


def release_readiness(analysis, required, ci=(), evidence=None):
    """Ready only with affirmative evidence: each required issue closed per v0.5, merged, and every gate of its quality profile passed;
    plus a non-empty CI history whose latest result per check passes. Missing evidence is never success.
    evidence = {issue: {'completed': True, 'merged': True, 'profile': <quality-policy profile>, 'gates': {gate: 'pass'}}}"""
    status = {r['id']: r['status'] for r in analysis['readiness']}
    profiles = json.loads((ROOT / 'contracts/quality-policy.json').read_text())['profiles']
    evidence = evidence or {}
    reasons = []
    for i in required:
        if status.get(i) != 'closed': reasons.append(f'{i}: unknown issue' if i not in status else f'{i}: {status[i]}'); continue
        ev = evidence.get(i) or {}
        if ev.get('completed') is not True: reasons.append(f'{i}: completion (not cancellation) not evidenced')
        if ev.get('merged') is not True: reasons.append(f'{i}: merge not evidenced')
        if ev.get('profile') not in profiles: reasons.append(f'{i}: quality profile not declared'); continue
        reasons += [f'{i}: gate {g} not passed' for g in profiles[ev['profile']] if (ev.get('gates') or {}).get(g) != 'pass']
    latest = {c['name']: c['status'] for c in sorted(ci, key=lambda c: c['at'])}
    if not latest: reasons.append('no CI results')
    reasons += [f'ci {n}: {v}' for n, v in sorted(latest.items()) if v != 'pass']
    if not required: reasons.append('no required issues declared')
    return {'ready': not reasons, 'reasons': reasons}


def parallel_opportunities(analysis):
    """Ready issues batched by explicit dependencies; v0.5 scope conflicts force serialization."""
    ready = {r['id'] for r in analysis['readiness'] if r['status'] == 'ready'}
    deps = {}
    for e in analysis['graph']['explicit']: deps.setdefault(e['from'], []).append(e['depends_on'])
    clash = {i: [] for i in ready}
    for c in analysis['graph']['scope_conflicts']:
        a, b = c['issues']
        if a in ready and b in ready:
            key = f'conflict:{min(a, b)}:{max(a, b)}'; clash[a].append(key); clash[b].append(key)
    return parallelism_advice([{'id': i, 'depends_on': [d for d in deps.get(i, []) if d in ready], 'files': clash[i]} for i in sorted(ready)])


def recommend(analysis):
    reasons = {}
    for r in analysis['readiness']:
        if r['status'] in ('blocked', 'needs_refinement'):
            for x in r['reasons']: reasons[x['code']] = reasons.get(x['code'], 0) + 1
    out = [{'action': f'resolve `{c}` ({n} issues)', 'basis': 'v0.5 readiness', 'auto_apply': False}
           for c, n in sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))]
    if reasons and not analysis['prioritization']['ranking']:
        out.append({'action': 'no issue is ready: supply authorization/workspace/claims context or refine specs', 'basis': 'empty ranking', 'auto_apply': False})
    return out


def health_report(analysis, ci=(), release_required=(), evidence=None):
    alerts = ([{'kind': 'blocked', 'subject': b['id'], 'detail': b['reasons']} for b in blocked(analysis)]
              + [{'kind': 'divergence:' + f['kind'], 'subject': f.get('issue') or f.get('pr') or '?', 'detail': [f['severity']]} for f in analysis['reconciliation']['findings']]
              + [{'kind': r['kind'], 'subject': r['name'], 'detail': []} for r in regressions(ci)]
              + [{'kind': 'dependency_cycle', 'subject': ','.join(c), 'detail': []} for c in analysis['graph']['cycles']])
    return {'alerts': alerts, 'counts': analysis['counts'], 'reconciliation_counts': analysis['reconciliation']['counts'],
            'release': release_readiness(analysis, release_required, ci, evidence),
            'next_missions': [{'id': r['id'], 'rank': r['rank']} for r in analysis['prioritization']['ranking'][:3]],
            'parallel': parallel_opportunities(analysis), 'unconfirmed_dependency_hypotheses': len(analysis['graph']['hypotheses']),
            'recommendations': recommend(analysis), 'read_only': True}


def fingerprint(alert):
    detail = json.dumps(alert.get('detail', []), sort_keys=True)
    return hashlib.sha256(f"{alert['kind']}|{alert['subject']}|{detail}".encode()).hexdigest()[:16]


def new_alerts(alerts, seen_path):
    """Only alerts not reported before. The seen file is rewritten to the current set, so a cleared alert that reappears
    (or whose detail changed) is reported again."""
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
    ap.add_argument('analysis', help='JSON produced by `jarvis_intel.py analyze`')
    ap.add_argument('--ci'); ap.add_argument('--release-required', action='append', default=[]); ap.add_argument('--seen')
    a = ap.parse_args()
    rep = health_report(json.loads(Path(a.analysis).read_text()), json.loads(Path(a.ci).read_text()) if a.ci else (), a.release_required)
    if a.seen: rep['alerts'] = new_alerts(rep['alerts'], a.seen)
    print(json.dumps(rep, indent=2))


if __name__ == '__main__': main()
