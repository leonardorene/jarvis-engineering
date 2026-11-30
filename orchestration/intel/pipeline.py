"""Deterministic analysis over a normalized snapshot. No I/O, no network, no external writes."""
from intel import contracts, graph, planner, prioritize, readiness, reconcile, risk


def collected_sources(snapshot):
    """Which evidence sources were actually queried, from the snapshot's own provenance (not from what they returned)."""
    s = snapshot.get('sources') or {}
    return {'github': bool((s.get('github') or {}).get('repos')) and not (s.get('github') or {}).get('truncated'), 'executions': 'executions' in s}


def assess_all(issues, report=None):
    """Risk/quality assessment of every issue; deterministic from the issues alone (release readiness recomputes it)."""
    ib = {i['id']: i for i in issues}
    report = report or graph.analyze(issues)
    open_deps = lambda i: sum(1 for d in report['deps'].get(i['id'], []) if ib.get(d, {}).get('state_type') not in graph.DONE)
    return {i['id']: risk.assess(i, open_deps(i)) for i in issues}


def analyze(snapshot, ctx=None, registry=None, now=None, known_benefit=None):
    ctx = ctx or {}
    issues = snapshot['issues']
    ib = {i['id']: i for i in issues}
    report = graph.analyze(issues)
    assessments = assess_all(issues, report)
    records = [readiness.classify(i, ib, report, ctx, assessments[i['id']]['gates'], snapshot['pull_requests']) for i in issues]
    rec_by = {r['id']: r for r in records}
    ranking = prioritize.prioritize(issues, records, assessments, report, known_benefit)
    plans = {i['id']: planner.plan_mission(i, rec_by[i['id']], assessments[i['id']], report, registry, now)
             for i in issues if rec_by[i['id']]['status'] == 'ready'}
    counts = {}
    for r in records: counts[r['status']] = counts.get(r['status'], 0) + 1
    return {'schema_version': '1.0', 'mode': 'read-only', 'external_changes': 'none', 'sources': snapshot['sources'],
            'acquired_at': snapshot['acquired_at'], 'snapshot_digest': contracts.snapshot_digest(snapshot), 'counts': counts,
            'graph': {k: report[k] for k in ('explicit', 'hypotheses', 'cycles', 'order', 'excluded_from_order', 'unresolved_refs', 'scope_conflicts')},
            'assessments': assessments, 'readiness': records, 'prioritization': ranking,
            'reconciliation': reconcile.reconcile(issues, snapshot['pull_requests'], snapshot['executions'], collected_sources(snapshot)),
            'missions': {k: v for k, v in plans.items()}}


def summary(result):
    rec = {r['id']: r for r in result['readiness']}
    lines = [f'Jarvis engineering intelligence (read-only; external changes: {result["external_changes"]})',
             'readiness: ' + ', '.join(f'{k}={v}' for k, v in sorted(result['counts'].items()))]
    lines.append('priority order (ready only):')
    for r in result['prioritization']['ranking']:
        lines.append(f'  {r["rank"]}. {r["id"]} [{r["priority"]}, risk {r["risk"]}, unblocks {r["unblocks_open_issues"]}]' +
                     (f' serialize with {",".join(r["serialize_with"])}' if r['serialize_with'] else ''))
    lines.append(f'cycles: {result["graph"]["cycles"] or "none"}; hypotheses (unconfirmed): {len(result["graph"]["hypotheses"])}')
    lines.append('reconciliation: ' + (', '.join(f'{k}={v}' for k, v in sorted(result['reconciliation']['counts'].items())) or 'no divergences'))
    lines.append('not ready:')
    for i, r in sorted(rec.items()):
        if r['status'] in ('blocked', 'needs_refinement'): lines.append(f'  {i} {r["status"]}: ' + '; '.join(x['code'] for x in r['reasons']))
    return '\n'.join(lines)
