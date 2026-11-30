"""Dependency graph: explicit edges are facts, inferred edges are hypotheses, scope overlaps are conflicts.

Only explicit edges (Linear `blockedBy` relations) take part in cycle detection, ordering and
blocking. Hypotheses never block and never order anything; they are listed for human confirmation.
"""

DONE = ('completed', 'canceled')


def explicit_edges(issues):
    """{id: set of ids it depends on}; `blocked_by` and the inverse `blocks` of other issues both count."""
    deps = {i['id']: set(i['blocked_by']) for i in issues}
    for i in issues:
        for target in i['blocks']:
            if target in deps: deps[target].add(i['id'])
    return deps


def hypotheses(issues, deps):
    """Inferred dependencies, each labelled `hypothesis` with its basis; never confirmed.

    Basis: another issue is mentioned in the text without a structured relation. Related-to links
    are not dependencies and are skipped.
    """
    ids = {i['id'] for i in issues}
    out = []
    for i in issues:
        for m in i['mentions']:
            if m in ids and m not in deps[i['id']] and i['id'] not in deps.get(m, ()) and m not in i['related']:
                out.append({'from': i['id'], 'depends_on': m, 'kind': 'hypothesis', 'basis': 'mentioned in description without a relation'})
    return sorted(out, key=lambda h: (h['from'], h['depends_on']))


def find_cycles(deps):
    """Strongly connected components with more than one node, or self-loops (iterative Tarjan)."""
    index, low, on, stack, out, n = {}, {}, set(), [], [], [0]
    nbrs = lambda x: iter(sorted(d for d in deps[x] if d in deps))
    for root in sorted(deps):
        if root in index: continue
        work = [(root, nbrs(root))]
        index[root] = low[root] = n[0]; n[0] += 1; stack.append(root); on.add(root)
        while work:
            node, it = work[-1]
            for nxt in it:
                if nxt not in index:
                    index[nxt] = low[nxt] = n[0]; n[0] += 1; stack.append(nxt); on.add(nxt)
                    work.append((nxt, nbrs(nxt)))
                    break
                if nxt in on: low[node] = min(low[node], index[nxt])
            else:
                work.pop()
                if work: low[work[-1][0]] = min(low[work[-1][0]], low[node])
                if low[node] == index[node]:
                    comp = []
                    while True:
                        w = stack.pop(); on.discard(w); comp.append(w)
                        if w == node: break
                    if len(comp) > 1 or node in deps[node]: out.append(sorted(comp))
    return sorted(out)


def topological_order(deps):
    """Dependencies first, ties by id (Kahn). Nodes inside a cycle are excluded and returned separately."""
    known = {k: {d for d in v if d in deps} for k, v in deps.items()}
    cyc = {n for c in find_cycles(known) for n in c}
    rem = {k: {d for d in v if d not in cyc} for k, v in known.items() if k not in cyc}
    order = []
    while rem:
        ready = sorted(k for k, v in rem.items() if not v)
        if not ready: break
        order += ready
        for k in ready: del rem[k]
        for v in rem.values(): v.difference_update(ready)
    return order, sorted(cyc)


def _overlap(a, b):
    return a == b or a.startswith(b + '/') or b.startswith(a + '/')


def reachable(deps, start):
    seen, todo = set(), [start]
    while todo:
        for d in deps.get(todo.pop(), ()):
            if d not in seen: seen.add(d); todo.append(d)
    return seen


def transitive_blockers(deps, by_id, cycles, start):
    """Root causes behind `start` that a direct-dependency check would miss: cycles, unresolved and canceled issues.

    Walks explicit dependencies and stops at completed issues. Returns (kind, node, path) with kind in
    cycle / unresolved / canceled; unresolved and canceled are listed only beyond the direct dependencies.
    """
    in_cycle = {n for c in cycles for n in c}
    own = next((set(c) for c in cycles if start in c), set())
    out, seen, todo = [], {start}, [(start, [start])]
    while todo:
        node, path = todo.pop(0)
        for d in sorted(deps.get(node, ())):
            if d in seen: continue
            seen.add(d); p = path + [d]
            issue = by_id.get(d)
            if issue is None:
                if len(p) > 2: out.append(('unresolved', d, p))
                continue
            if issue['state_type'] == 'completed': continue
            if issue['state_type'] == 'canceled':
                if len(p) > 2: out.append(('canceled', d, p))
                continue
            if d in in_cycle and d not in own: out.append(('cycle', d, p))
            todo.append((d, p))
    return out


def scope_conflicts(issues, deps):
    """Open issues with overlapping scope. A dependency path only orders their *start*: it never hides the overlap
    (`ordered_by_dependency` says so), because an agent may still be active on the earlier one."""
    open_ = [i for i in issues if i['state_type'] not in DONE and i['scope']]
    out = []
    for n, a in enumerate(open_):
        for b in open_[n + 1:]:
            shared = sorted({x for x in a['scope'] for y in b['scope'] if _overlap(x, y)} |
                            {y for x in a['scope'] for y in b['scope'] if _overlap(x, y)})
            if not shared: continue
            ordered = b['id'] in reachable(deps, a['id']) or a['id'] in reachable(deps, b['id'])
            out.append({'issues': sorted([a['id'], b['id']]), 'shared_scope': shared, 'ordered_by_dependency': ordered})
    return out


def analyze(issues):
    """Full graph report over normalized issues."""
    deps = explicit_edges(issues)
    known = {i['id'] for i in issues}
    order, in_cycle = topological_order(deps)
    return {
        'explicit': [{'from': k, 'depends_on': d, 'kind': 'explicit', 'basis': 'Linear blockedBy relation'}
                     for k in sorted(deps) for d in sorted(deps[k])],
        'hypotheses': hypotheses(issues, deps),
        'cycles': find_cycles({k: {d for d in v if d in known} for k, v in deps.items()}),
        'order': order, 'excluded_from_order': in_cycle,
        'unresolved_refs': sorted({(k, d) for k, v in deps.items() for d in v if d not in known}),
        'scope_conflicts': scope_conflicts(issues, deps),
        'deps': {k: sorted(v) for k, v in deps.items()},
    }
