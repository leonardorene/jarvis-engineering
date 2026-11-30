#!/usr/bin/env python3
"""v0.8 Proactive Engineering: read-only health report layered on the v0.5 analysis (`intel.pipeline.analyze`).

Readiness, dependency graph, reconciliation and prioritization are taken from v0.5, not recomputed. Added here: CI regression
detection, release readiness, parallel opportunities, alert de-duplication and a recommendation summary. No Linear/GitHub calls,
no card changes; the de-dup file is local.
"""
import argparse
import hashlib
import json
import re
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


REVISION = re.compile(r'[0-9a-f]{40}([0-9a-f]{24})?')  # full SHA-1 or SHA-256 object id; branches, tags and short SHAs are mutable/ambiguous


def immutable_revision(rev):
    return isinstance(rev, str) and REVISION.fullmatch(rev) is not None


def _gate(entry):
    """Gate evidence: {'status': 'pass', 'revision': <sha>}. A legacy bare 'pass' string is read but carries no revision."""
    return (entry, None) if isinstance(entry, str) else ((entry.get('status'), entry.get('revision')) if isinstance(entry, dict) else (None, None))


def release_readiness(analysis, required, ci=(), evidence=None, revision=None):
    """Ready only with affirmative evidence bound to ONE immutable target `revision` (full commit SHA):
    - each required issue is closed per v0.5, completed (not canceled), merged, and its completion/merge evidence was verified at
      `revision` (the release revision contains the merge);
    - every gate of its declared quality profile passed at `revision`;
    - CI: every check ever reported has a latest run on `revision` that passed; runs on other SHAs (older or newer) never count, and a
      check seen only on other SHAs blocks.
    Missing, malformed, divergent or legacy (revision-less) evidence is never success.
    evidence = {issue: {'completed': True, 'state_type': 'completed', 'merged': True, 'revision': sha, 'merge_commit': sha?,
                        'profile': <quality-policy profile>, 'gates': {gate: {'status': 'pass', 'revision': sha}}}}
    ci = [{'name', 'status', 'at', 'sha'}]"""
    status = {r['id']: r['status'] for r in analysis['readiness']}
    profiles = json.loads((ROOT / 'contracts/quality-policy.json').read_text())['profiles']
    evidence = evidence or {}
    reasons = []
    bound = immutable_revision(revision)
    if revision is None: reasons.append('target revision not declared')
    elif not bound: reasons.append('target revision is not an immutable full commit SHA')
    for i in required:
        if status.get(i) != 'closed': reasons.append(f'{i}: unknown issue' if i not in status else f'{i}: {status[i]}'); continue
        ev = evidence.get(i) or {}
        canceled = ev.get('canceled') is True or ev.get('state_type', 'completed') != 'completed'
        if canceled: reasons.append(f'{i}: issue canceled, not completed')
        elif ev.get('completed') is not True: reasons.append(f'{i}: completion (not cancellation) not evidenced')
        if ev.get('merged') is not True: reasons.append(f'{i}: merge not evidenced')
        if 'merge_commit' in ev and not immutable_revision(ev['merge_commit']): reasons.append(f'{i}: merge commit is not a full SHA')
        if ev.get('revision') is None: reasons.append(f'{i}: evidence not bound to a revision')
        elif bound and ev['revision'] != revision: reasons.append(f'{i}: evidence revision {ev["revision"]} differs from target')
        if ev.get('profile') not in profiles: reasons.append(f'{i}: quality profile not declared'); continue
        gates = ev.get('gates') if isinstance(ev.get('gates'), dict) else {}
        for g in profiles[ev['profile']]:
            st, rev = _gate(gates.get(g))
            if st != 'pass': reasons.append(f'{i}: gate {g} not passed')
            elif rev is None: reasons.append(f'{i}: gate {g} not bound to a revision')
            elif bound and rev != revision: reasons.append(f'{i}: gate {g} passed on another revision')
    runs = sorted(ci, key=lambda c: c['at'])
    if not runs: reasons.append('no CI results')
    on_target = {c['name']: c['status'] for c in runs if bound and c.get('sha') == revision}
    for n in sorted({c['name'] for c in runs}):
        if n not in on_target: reasons.append(f'ci {n}: no run on target revision')
        elif on_target[n] != 'pass': reasons.append(f'ci {n}: {on_target[n]}')
    if not required: reasons.append('no required issues declared')
    return {'ready': not reasons, 'revision': revision, 'reasons': reasons}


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


def health_report(analysis, ci=(), release_required=(), evidence=None, revision=None):
    alerts = ([{'kind': 'blocked', 'subject': b['id'], 'detail': b['reasons']} for b in blocked(analysis)]
              + [{'kind': 'divergence:' + f['kind'], 'subject': f.get('issue') or f.get('pr') or '?', 'detail': [f['severity']]} for f in analysis['reconciliation']['findings']]
              + [{'kind': r['kind'], 'subject': r['name'], 'detail': []} for r in regressions(ci)]
              + [{'kind': 'dependency_cycle', 'subject': ','.join(c), 'detail': []} for c in analysis['graph']['cycles']])
    return {'alerts': alerts, 'counts': analysis['counts'], 'reconciliation_counts': analysis['reconciliation']['counts'],
            'release': release_readiness(analysis, release_required, ci, evidence, revision),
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
    ap.add_argument('--evidence', help='JSON {issue: evidence} (see release_readiness)')
    ap.add_argument('--revision', help='immutable target revision (full commit SHA) all release evidence must be bound to')
    a = ap.parse_args()
    load = lambda f: json.loads(Path(f).read_text()) if f else None
    rep = health_report(load(a.analysis), load(a.ci) or (), a.release_required, load(a.evidence), a.revision)
    if a.seen: rep['alerts'] = new_alerts(rep['alerts'], a.seen)
    print(json.dumps(rep, indent=2))


if __name__ == '__main__': main()
