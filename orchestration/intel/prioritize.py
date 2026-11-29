"""Prioritization of ready issues. Deterministic and explainable; no effort, cost or business-value estimates.

Order: original tracker priority (Urgent first; unset last), then how many open issues each unblocks via
explicit dependencies, then a human-supplied `known_benefit` ordinal (never invented), then lower risk
first, then id. Overlapping-scope issues are flagged so they are serialized, not run in parallel.
"""
from intel import graph

PRIORITY_NAMES = {0: 'none', 1: 'urgent', 2: 'high', 3: 'medium', 4: 'low'}
RISK_RANK = {'low': 0, 'medium': 1, 'high': 2, 'unknown': 3}


def unblock_counts(issues, deps):
    """Open issues that transitively depend on each issue through explicit edges."""
    open_ids = {i['id'] for i in issues if i['state_type'] not in graph.DONE}
    counts = {i['id']: 0 for i in issues}
    for oid in open_ids:
        for d in graph.reachable(deps, oid):
            if d in counts and d != oid: counts[d] += 1
    return counts


def prioritize(issues, readiness_records, assessments, report, known_benefit=None):
    known_benefit = known_benefit or {}
    ib = {i['id']: i for i in issues}
    ready = [r['id'] for r in readiness_records if r['status'] == 'ready']
    unblocks = unblock_counts(issues, report['deps'])
    conflicts = {}
    for c in report['scope_conflicts']:
        a, b = c['issues']
        if a in ready and b in ready:
            conflicts.setdefault(a, []).append(b); conflicts.setdefault(b, []).append(a)
    def key(i):
        p = ib[i]['priority']
        return (p if p else 5, -unblocks[i], -(known_benefit.get(i) or 0), RISK_RANK[assessments[i]['risk']['level']], i)
    rows = []
    for rank, iid in enumerate(sorted(ready, key=key), 1):
        p = ib[iid]['priority']
        rows.append({'rank': rank, 'id': iid, 'title': ib[iid]['title'], 'priority': PRIORITY_NAMES[p] if p is not None else 'unknown',
                     'unblocks_open_issues': unblocks[iid], 'known_benefit': known_benefit.get(iid), 'risk': assessments[iid]['risk']['level'],
                     'serialize_with': sorted(conflicts.get(iid, [])),
                     'basis': ['tracker priority' + ('' if p else ' (unset: ranked last)'), 'explicit dependents', 'supplied benefit' if iid in known_benefit else 'no benefit supplied', 'risk (lower first)']})
    return {'estimates': 'none: effort, cost and business value are not estimated', 'ranking': rows}
