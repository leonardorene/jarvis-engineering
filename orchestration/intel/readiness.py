"""Readiness: ready / blocked / needs_refinement / in_progress, with the reasons behind each.

Missing data never counts as absence of a blocker. `ready` requires affirmative evidence for every
gating fact (relations fetched, dependencies done, authorization granted, workspace available,
required quality gates runnable, no ownership overlap). Closed issues are reported as `closed`
and excluded from planning.
"""
from intel import graph
from resilience import can_claim

STATUSES = ('ready', 'blocked', 'needs_refinement', 'in_progress')


def _reason(code, detail): return {'code': code, 'detail': detail}


def refinement_reasons(issue):
    """Definition gaps. A truncated description cannot prove anything missing, so it yields none (see blocker_reasons)."""
    out = []
    if issue['description_truncated']: return out
    if not issue['description_present']: out.append(_reason('no_description', 'issue has no description'))
    if not issue['acceptance_criteria']: out.append(_reason('no_acceptance_criteria', 'no acceptance criteria or Given/When/Then found'))
    if not issue['scope']: out.append(_reason('no_scope', 'no declared scope'))
    return out


def active_ids(issues_by_id, prs, ctx):
    """Issues an agent may still be working on: started, with an open linked PR, or claimed."""
    out = {i for i, x in issues_by_id.items() if x['state_type'] == 'started'}
    out |= {r for p in prs if p['state'] == 'open' for r in p['issue_refs']}
    return out | {c.get('scope') for c in (ctx.get('claims') or [])}


def blocker_reasons(issue, issues_by_id, report, ctx, gates, prs=()):
    out, iid = [], issue['id']
    if issue['description_truncated']:
        out.append(_reason('description_truncated', 'description is truncated in the source payload; fetch the full issue'))
    if not issue['relations_known']:
        out.append(_reason('relations_unknown', 'relations were not fetched; absence of blockers is unproven'))
    for cyc in report['cycles']:
        if iid in cyc: out.append(_reason('dependency_cycle', 'in a dependency cycle with ' + ', '.join(x for x in cyc if x != iid)))
    for dep in report['deps'].get(iid, []):
        d = issues_by_id.get(dep)
        if d is None: out.append(_reason('dependency_unresolved', f'{dep} is not in the snapshot'))
        elif d['state_type'] == 'canceled': out.append(_reason('dependency_canceled', f'{dep} was canceled; the dependency needs a decision'))
        elif d['state_type'] != 'completed': out.append(_reason('dependency_open', f'{dep} is {d["state"] or "in unknown state"}'))
    labels = {'cycle': ('blocked_by_cycle', 'depends (transitively) on a dependency cycle at {0}, via {1}'),
              'unresolved': ('blocked_by_unresolved_dependency', 'depends (transitively) on {0}, which is not in the snapshot, via {1}'),
              'canceled': ('blocked_by_canceled_dependency', 'depends (transitively) on canceled {0}, via {1}')}
    for kind, node, path in graph.transitive_blockers(report['deps'], issues_by_id, report['cycles'], iid):
        out.append(_reason(labels[kind][0], labels[kind][1].format(node, ' -> '.join(path))))
    auth = (ctx.get('authorizations') or {}).get(iid)
    if auth is not True: out.append(_reason('authorization_denied' if auth is False else 'authorization_unknown', f'no authorization granted for {iid}'))
    repos = issue['repos']
    if not repos: out.append(_reason('workspace_unknown', 'no repository or workspace declared'))
    for r in repos:
        avail = ((ctx.get('workspaces') or {}).get(r) or {}).get('available')
        if avail is not True: out.append(_reason('workspace_unavailable' if avail is False else 'workspace_unknown', f'workspace {r!r} is not confirmed available'))
    claims = ctx.get('claims')
    if claims is None: out.append(_reason('ownership_unknown', 'no claim registry supplied; absence of ownership conflicts is unconfirmed'))
    claims = claims or []
    for s in issue['scope']:
        errs = can_claim(claims, {'role': f'executor:{iid}', 'scope': s, 'agent': f'candidate:{iid}'})
        errs += [f'scope {s!r} overlaps claimed {c["scope"]!r} held by {c["agent"]}' for c in claims
                 if c.get('scope') != s and c.get('scope') and graph._overlap(s, str(c['scope'])) and c['agent'] != f'candidate:{iid}']
        out += [_reason('ownership_conflict', e) for e in errs]
    active = active_ids(issues_by_id, prs, ctx)
    for other in issues_by_id.values():
        if other['id'] != iid and other['id'] in active and other['state_type'] not in graph.DONE and other['scope'] and issue['scope']:
            shared = [s for s in issue['scope'] for t in other['scope'] if graph._overlap(s, t)]
            # an explicit dependency orders the work but does not release the scope while the other issue is still active
            if shared: out.append(_reason('ownership_conflict', f'scope shared with active {other["id"]}: {sorted(set(shared))[0]}'))
    available = ctx.get('available_gates')
    if available is None: out.append(_reason('gate_availability_unknown', 'no information on which quality gates can run'))
    else:
        missing = sorted(set(gates) - set(available))
        if missing: out.append(_reason('gate_unavailable', 'required gates not runnable: ' + ', '.join(missing)))
    return out


def classify(issue, issues_by_id, report, ctx, gates, prs=()):
    """One readiness record. Precedence: closed, in_progress, needs_refinement, blocked, ready."""
    iid = issue['id']
    if issue['state_type'] in graph.DONE: return {'id': iid, 'status': 'closed', 'reasons': [], 'warnings': []}
    linked_open = [p for p in prs if iid in p['issue_refs'] and p['state'] == 'open']
    claimed = [c for c in (ctx.get('claims') or []) if c.get('scope') == iid]
    refine = refinement_reasons(issue)
    block = blocker_reasons(issue, issues_by_id, report, ctx, gates, prs)
    if issue['state_type'] == 'started' or linked_open or claimed:
        why = ['state is ' + str(issue['state'])] if issue['state_type'] == 'started' else []
        why += [f'open PR {p["repo"]}#{p["number"]}' for p in linked_open] + [f'claimed by {c["agent"]}' for c in claimed]
        return {'id': iid, 'status': 'in_progress', 'reasons': [_reason('in_progress', '; '.join(why))], 'warnings': refine + block}
    if refine: return {'id': iid, 'status': 'needs_refinement', 'reasons': refine, 'warnings': block}
    if block: return {'id': iid, 'status': 'blocked', 'reasons': block, 'warnings': []}
    return {'id': iid, 'status': 'ready', 'reasons': [], 'warnings': []}


def continuity_eligibility(plan, state=None, mission_scope=None):
    """Deterministic activity admission: global stops freeze all; local stops propagate only downstream."""
    from resilience import continuity_errors
    state = state or {}
    errors = continuity_errors(plan, len(plan.get('criteria', [])), mission_scope if mission_scope is not None else sorted({s for a in plan.get('activities', []) for s in a.get('scope', [])}))
    if errors: return {'eligible': [], 'blocked': [], 'errors': errors}
    activities = {a['id']: a for a in plan['activities']}
    ordered, _ = graph.topological_order({a['id']: set(a['depends_on']) for a in plan['activities']})
    states = state.get('activities', {})
    global_stop = bool(state.get('global_blockers')) or state.get('suspended') is True
    blocked = set()
    for b in state.get('local_blockers', []):
        blocked.add(b['activity_id'])
    changed = True
    while changed:
        changed = False
        for a in plan['activities']:
            if a['id'] not in blocked and any(dep in blocked for dep in a['depends_on']): blocked.add(a['id']); changed = True
    complete = {'passed', 'waived', 'not_applicable'}
    eligible = [] if global_stop else [aid for aid in ordered if aid not in blocked and states.get(aid, 'pending') == 'pending' and all(states.get(d, 'pending') in complete for d in activities[aid]['depends_on'])]
    return {'eligible': eligible, 'blocked': sorted(blocked | (set(activities) if global_stop else set())), 'errors': []}
