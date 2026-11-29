"""Reconciliation of observed state across Linear, GitHub, CI and execution records.

Read-only: it reports divergences and a recommended human action. It never changes an external
state, and an absent signal is reported as unknown rather than as agreement.
"""
SEVERITY = {'done_without_evidence': 'high', 'done_with_open_pr': 'high', 'pending_tests': 'medium', 'pr_without_issue': 'medium',
            'merged_pr_issue_open': 'medium', 'pr_unknown_issue': 'low', 'started_without_trace': 'low'}
CI_SEVERITY = {'failure': 'high', 'pending': 'medium', 'none': 'medium', 'unknown': 'medium'}


def _finding(kind, issue=None, pr=None, observed=None, action='', severity=None):
    return {'kind': kind, 'severity': severity or SEVERITY[kind], 'issue': issue, 'pr': pr, 'observed': observed or {}, 'recommendation': action}


def _pr_ref(p): return f'{p["repo"]}#{p["number"]}'


def reconcile(issues, prs, executions=()):
    """Findings sorted by severity, kind and reference; `external_changes` is always none."""
    by_issue = {i['id']: i for i in issues}
    linked = {i['id']: [p for p in prs if i['id'] in p['issue_refs']] for i in issues}
    exec_by = {}
    for e in executions: exec_by.setdefault(e['task_id'], []).append(e)
    out = []
    for i in issues:
        iid, ps, ex = i['id'], linked[i['id']], exec_by.get(i['id'], [])
        obs = {'linear': i['state'], 'github': [f'{_pr_ref(p)}:{p["state"]}:ci={p["ci"]}' for p in ps], 'executions': [e['state'] for e in ex]}
        merged_ok = [p for p in ps if p['state'] == 'merged' and p['ci'] == 'success']
        exec_ok = [e for e in ex if e['complete'] and not e['tests_required_unmet']]
        if i['state_type'] == 'completed':
            if not merged_ok and not exec_ok:
                out.append(_finding('done_without_evidence', iid, None, obs, 'Reopen or attach evidence (merged PR with passing CI, or a complete execution record) before trusting Done.'))
            for p in ps:
                if p['state'] == 'open': out.append(_finding('done_with_open_pr', iid, _pr_ref(p), obs, 'Issue is Done but a linked PR is still open; confirm the work is actually delivered.'))
        elif i['state_type'] in ('started', 'unstarted', 'backlog', 'triage'):
            for p in ps:
                if p['state'] == 'merged': out.append(_finding('merged_pr_issue_open', iid, _pr_ref(p), obs, 'A linked PR merged but the issue is not Done; verify acceptance and update the issue manually.'))
            if i['state_type'] == 'started' and not ps and not ex:
                out.append(_finding('started_without_trace', iid, None, obs, 'In progress with no PR or execution record; confirm someone is working on it.'))
    for p in prs:
        ref = _pr_ref(p)
        known = [r for r in p['issue_refs'] if r in by_issue]
        if p['state'] == 'open' and not p['issue_refs']:
            out.append(_finding('pr_without_issue', None, ref, {'github': f'{p["state"]}:ci={p["ci"]}'}, 'Open PR names no issue; link or create one (deduplicated) before review.'))
        elif p['issue_refs'] and not known:
            out.append(_finding('pr_unknown_issue', None, ref, {'refs': p['issue_refs']}, 'Referenced issue is not in this snapshot; it may be outside the fetched scope.'))
        if p['state'] in ('open', 'merged') and p['ci'] != 'success':
            sev = CI_SEVERITY[p['ci']] if p['state'] == 'merged' or p['ci'] == 'failure' else ('low' if p['draft'] else 'medium')
            out.append(_finding('pending_tests', known[0] if known else None, ref, {'ci': p['ci'], 'pr_state': p['state'], 'draft': p['draft']},
                                {'failure': 'CI failed; fix or explain before relying on this PR.', 'pending': 'CI still running; wait for it.',
                                 'none': 'No CI checks reported; run the required gates locally and attach evidence.',
                                 'unknown': 'CI state was not observed; fetch it before trusting this PR.'}[p['ci']], sev))
    rank = {'high': 0, 'medium': 1, 'low': 2}
    out.sort(key=lambda f: (rank[f['severity']], f['kind'], f['issue'] or '', f['pr'] or ''))
    counts = {}
    for f in out: counts[f['kind']] = counts.get(f['kind'], 0) + 1
    return {'mode': 'read-only', 'external_changes': 'none', 'findings': out, 'counts': counts}
