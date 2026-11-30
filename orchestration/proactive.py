#!/usr/bin/env python3
"""v0.8 Proactive Engineering: read-only health report layered on the v0.5 analysis (`intel.pipeline.analyze`).

Readiness, dependency graph, reconciliation and prioritization are taken from v0.5, not recomputed. Added here: CI regression
detection, release readiness, parallel opportunities, alert de-duplication and a recommendation summary. No Linear/GitHub calls,
no card changes; the de-dup file is local. Release readiness runs read-only local `git` queries (object existence, ancestry).
"""
import argparse
import hashlib
import json
import math
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from efficiency import parallelism_advice
from intel import contracts, pipeline
from validate import ROOT


def blocked(analysis):
    return [{'id': r['id'], 'reasons': sorted(x['code'] for x in r['reasons'])} for r in analysis['readiness'] if r['status'] == 'blocked']


def ci_time(at):
    """CI run time as UTC epoch seconds, or None when invalid/ambiguous. Strings must be ISO-8601 WITH a UTC offset ('Z' or
    +hh:mm): a naive local time cannot be ordered against other runs. Numbers (legacy fixtures) are read as UTC epoch seconds;
    booleans, NaN and infinities are rejected."""
    if isinstance(at, bool): return None
    try:
        if isinstance(at, (int, float)):
            v = float(at)  # OverflowError for huge ints
            return v if math.isfinite(v) else None
        if not isinstance(at, str): return None
        t = datetime.fromisoformat(at.strip())
        if t.tzinfo is None or t.utcoffset() is None: return None
        return t.astimezone(timezone.utc).timestamp()  # extreme dates/offsets can overflow here
    except (ValueError, OverflowError, OSError):
        return None


def _ci_runs(ci):
    """Well-formed CI runs (each with `_t`, UTC epoch seconds), chronologically ordered, plus reasons for the rest.
    A run is {'name': str, 'status': str, 'at': timezone-aware ISO-8601 | epoch seconds, 'sha'?}."""
    if not isinstance(ci, (list, tuple)): return [], ['ci: history is not a list']
    good, bad = [], []
    for n, c in enumerate(ci):
        if not (isinstance(c, dict) and isinstance(c.get('name'), str) and c['name'] and isinstance(c.get('status'), str)):
            bad.append(f'ci entry {n}: malformed (needs name, status, at)'); continue
        t = ci_time(c.get('at'))
        if t is None: bad.append(f'ci entry {n}: timestamp invalid or without UTC offset'); continue
        good.append({**c, '_t': t})
    return sorted(good, key=lambda c: c['_t']), bad


def regressions(ci, recurring_min=2):
    """ci: [{'name','status','at'}]. Regression = pass then latest fail; recurring = failed >= recurring_min times, latest fail.
    Malformed runs are skipped here; release_readiness reports them."""
    by, out = {}, []
    for c in _ci_runs(ci)[0]: by.setdefault(c['name'], []).append(c['status'])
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


def _git(path, *args):
    """Read-only git query. Returns the exit code, or None when git cannot be run there."""
    try: return subprocess.run(['git', '-C', str(path), *args], capture_output=True, timeout=10).returncode
    except (OSError, subprocess.SubprocessError): return None


def _object_type(path, oid):
    """Exact type of object `oid` (no dereference: an annotated tag stays 'tag'), or None if absent / git unavailable."""
    try: r = subprocess.run(['git', '-C', str(path), 'cat-file', '-t', oid], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError): return None
    return r.stdout.strip() if r.returncode == 0 else None


OID_LENGTH = {'sha1': 40, 'sha256': 64}


def _git_out(path, *args):
    """Read-only git query returning stripped stdout, or None on failure."""
    try: r = subprocess.run(['git', '-C', str(path), *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError): return None
    return r.stdout.strip() if r.returncode == 0 else None


def _exact_oid(path, oid):
    """None when `oid` is a complete object id of this repository, else the reason. Git resolves a shorter hex string as an
    abbreviation (a 40-hex id is a prefix in a SHA-256 repository), so the length must match the repo's object format AND the
    resolved id must equal the input literally."""
    fmt = _git_out(path, 'rev-parse', '--show-object-format')
    if fmt not in OID_LENGTH: return 'repository object format unknown'
    if len(oid) != OID_LENGTH[fmt]: return f'is not a full {fmt} object id ({len(oid)} hex, needs {OID_LENGTH[fmt]})'
    resolved = _git_out(path, 'rev-parse', '--verify', '--quiet', f'{oid}^{{object}}')
    if resolved is None: return None  # absent: reported by the object-type / ancestry checks
    return None if resolved == oid else f'resolves to a different object {resolved}'


def _pr_shape(pr):
    """Reason when a snapshot PR record is not in canonical form, else None. Links are only read from canonical records."""
    if not isinstance(pr, dict): return 'pull request record is not an object'
    if not isinstance(pr.get('repo'), str) or not pr['repo']: return 'pull request without a repo'
    if not isinstance(pr.get('number'), int) or isinstance(pr.get('number'), bool) or pr['number'] <= 0: return f"PR {pr['repo']}#{pr.get('number')!r}: number is not a positive integer"
    v = pr.get('issue_refs')
    if v is not None and not (isinstance(v, list) and all(isinstance(x, str) and contracts.ISSUE_ID_RE.fullmatch(x) for x in v)):
        return f"PR {pr['repo']}#{pr['number']}: issue_refs is not a list of canonical issue ids"
    return None


LINK_KEYS = {'issue', 'repo', 'number'}


def release_links(links, required):
    """Validate the operator-supplied release map: [{'issue': <ID>, 'repo': <owner/name>, 'number': <PR>}], exactly those keys.
    It is the ONLY implementation link the release gate accepts; PR free text (title, branch, body, `issue_refs`) never is.
    The map is operator input, reviewable in the change that ships it, and NOT cryptographically authenticated.
    Returns ({issue: [(repo, number)]}, reasons). Exhaustive and exact: every required issue needs an entry, no entry may name an
    issue outside the release, no duplicates, no extra keys (an assertion such as `reviewed: true` is not proof and is refused)."""
    if links is None: return {}, ['release link map not provided (explicit issue -> repo/PR map required)']
    if not isinstance(links, list) or not links: return {}, ['release link map is not a non-empty list']
    out, reasons, seen = {}, [], set()
    for n, e in enumerate(links):
        if not isinstance(e, dict) or set(e) != LINK_KEYS:
            reasons.append(f'release link {n}: must have exactly the keys issue, repo, number'); continue
        i, repo, num = e['issue'], e['repo'], e['number']
        if not (isinstance(i, str) and contracts.ISSUE_ID_RE.fullmatch(i)): reasons.append(f'release link {n}: issue is not a canonical id'); continue
        if not (isinstance(repo, str) and repo): reasons.append(f'release link {n}: repo is not a non-empty string'); continue
        if not isinstance(num, int) or isinstance(num, bool) or num <= 0: reasons.append(f'release link {n}: number is not a positive integer'); continue
        if (i, repo, num) in seen: reasons.append(f'release link {n}: duplicate {i} -> {repo}#{num}'); continue
        seen.add((i, repo, num)); out.setdefault(i, []).append((repo, num))
    wanted = set(required) if isinstance(required, (list, tuple)) else set()
    reasons += [f'release link map names {i}, which is not a required issue' for i in sorted(set(out) - wanted)]
    reasons += [f'{i}: no entry in the release link map' for i in sorted(wanted - set(out)) if isinstance(i, str)]
    return out, reasons


ASSESSMENT_KEYS = ('gates', 'profile_gates', 'spec_required_gates')


def _gate_view(a):
    """The gate-relevant part of an assessment, order-insensitive."""
    return {**{k: sorted(a.get(k) or []) for k in ASSESSMENT_KEYS}, 'profiles': sorted((a.get('risk') or {}).get('profiles') or [])}


def canonical_gates(analysis, issue, profile, profiles, recomputed=None):
    """Gates a release must see passed: the v0.5 assessment (risk profiles + spec-required + `gate:` labels), the mission plan when
    one exists, and the declared effective profile. With `recomputed` (assessments re-derived from the digest-verified snapshot),
    an analysis or mission whose gate set diverges from it is rejected, and the recomputed gates are always required, so an edited
    analysis cannot drop a gate. Returns (gates, reasons); without an assessment the set is unknown."""
    a = (analysis.get('assessments') or {}).get(issue)
    if not isinstance(a, dict) or not isinstance(a.get('gates'), list): return set(), [f'{issue}: no v0.5 assessment, canonical gates unknown']
    gates, reasons = set(a['gates']) | set(a.get('profile_gates') or []) | set(a.get('spec_required_gates') or []), []
    mission = ((analysis.get('missions') or {}).get(issue) or {}).get('mission') or {}
    qg = mission.get('quality_gates') or {}
    if recomputed is not None:
        r = recomputed.get(issue)
        if r is None: reasons.append(f'{issue}: not assessable from snapshot')
        else:
            truth = _gate_view(r)
            if _gate_view(a) != truth: reasons.append(f'{issue}: analysis assessment differs from snapshot')
            if qg and {'gates': sorted(qg.get('gates') or []), 'spec_required_gates': sorted(qg.get('spec_required_gates') or []),
                       'profiles': sorted(qg.get('profiles') or [])} != {k: truth[k] for k in ('gates', 'spec_required_gates', 'profiles')}:
                reasons.append(f'{issue}: mission quality gates differ from snapshot assessment')
            gates |= {g for k in ASSESSMENT_KEYS for g in truth[k]}
            a = {**a, 'risk': {**(a.get('risk') or {}), 'profiles': sorted(set(_gate_view(a)['profiles']) | set(truth['profiles']))}}
    gates |= set(qg.get('gates') or []) | set(qg.get('spec_required_gates') or [])
    for prof in sorted(set((a.get('risk') or {}).get('profiles') or []) | set(qg.get('profiles') or [])):  # canonical profiles
        if prof in profiles: gates |= set(profiles[prof])
        else: reasons.append(f'{issue}: canonical quality profile {prof!r} unknown')
    if profile is not None:
        if profile in profiles: gates |= set(profiles[profile])
        else: reasons.append(f'{issue}: declared quality profile {profile!r} unknown')
    return gates, reasons


def snapshot_shape(snapshot):
    """Reasons when the snapshot is not in the canonical normalized form (`intel.contracts.build_snapshot`). Nothing is read from a
    non-canonical snapshot: wrong types could otherwise raise, or match by substring/dict membership and link the wrong issue."""
    out = []
    issues, prs, repos = snapshot.get('issues'), snapshot.get('pull_requests'), snapshot.get('repositories')
    if not isinstance(issues, list): out.append('snapshot issues is not a list')
    else:
        for n, i in enumerate(issues):
            if not (isinstance(i, dict) and isinstance(i.get('id'), str) and i['id']): out.append(f'snapshot issue {n}: id is not a string'); break
            if i.get('state_type') is not None and not isinstance(i['state_type'], str): out.append(f"snapshot issue {i['id']}: state_type is not a string"); break
    if not isinstance(prs, list): out.append('snapshot pull_requests is not a list')
    else:
        bad = next((w for w in map(_pr_shape, prs) if w), None)
        if bad: out.append(f'snapshot pull request malformed: {bad}')
    if repos is not None and not (isinstance(repos, dict) and all(isinstance(k, str) and isinstance(v, dict) and isinstance(v.get('path'), (str, type(None)))
                                                               for k, v in repos.items())):
        out.append('snapshot repositories is not {name: {path: str}}')
    return out


def snapshot_uniqueness(snapshot):
    """Reasons when the snapshot holds two records for one issue id or one (repo, number) PR: a last-record-wins dict could then
    pick the favourable one (e.g. canceled + completed). Ids compare case-insensitively, PR numbers as text."""
    out, seen = [], {}
    for x in snapshot.get('issues') or []:
        k = str(x.get('id')).casefold() if isinstance(x, dict) else None
        seen[k] = seen.get(k, 0) + 1
    out += [f'snapshot has duplicate issue id {k!r}' for k, n in sorted(seen.items(), key=lambda kv: str(kv[0])) if n > 1]
    seen = {}
    for x in snapshot.get('pull_requests') or []:
        k = (str(x.get('repo')).casefold(), str(x.get('number'))) if isinstance(x, dict) else None
        seen[k] = seen.get(k, 0) + 1
    out += [f'snapshot has duplicate pull request {k[0]}#{k[1]}' if k else 'snapshot has malformed pull request records'
            for k, n in sorted(seen.items(), key=lambda kv: str(kv[0])) if n > 1]
    return out


def _provenance(issue, snapshot, revision, bound, targets):
    """Completion from the normalized v0.5 snapshot; merge from the PRs the release link map names for `issue` (`targets`), each of
    which must exist in the snapshot by exact (repo, number), be merged, and have a commit-typed merge_commit contained in the
    target revision (read-only git). Caller booleans and PR free text are not evidence."""
    issues = {i.get('id'): i for i in snapshot.get('issues') or [] if isinstance(i, dict)}
    si = issues.get(issue)
    if si is None: return [f'{issue}: not in snapshot, completion not verifiable']
    reasons = []
    if si.get('state_type') == 'canceled': reasons.append(f'{issue}: issue canceled, not completed')
    elif si.get('state_type') != 'completed': reasons.append(f'{issue}: snapshot state {si.get("state_type")!r} is not completed')
    by_key = {(p['repo'], p['number']): p for p in snapshot.get('pull_requests') or []}  # shape + uniqueness already enforced
    merged = []
    for repo, num in targets:
        p = by_key.get((repo, num))
        if p is None: reasons.append(f'{issue}: mapped PR {repo}#{num} not in snapshot')
        elif p.get('state') != 'merged': reasons.append(f'{issue}: mapped PR {repo}#{num} is {p.get("state")!r}, not merged')
        else: merged.append(p)
    repos = snapshot.get('repositories') or {}
    for p in merged:
        ref = f"{issue}: PR {p.get('repo')}#{p.get('number')}"
        mc = p.get('merge_commit')
        if not immutable_revision(mc): reasons.append(f'{ref}: merge commit not in snapshot as a full SHA'); continue
        path = (repos.get(p.get('repo')) or {}).get('path')
        if not path: reasons.append(f'{ref}: repository path not in snapshot, merge ancestry not verifiable'); continue
        if not bound: continue
        why = _exact_oid(path, revision)
        if why: reasons.append(f'{ref}: target revision {why}'); continue
        why = _exact_oid(path, mc)
        if why: reasons.append(f'{ref}: merge commit {mc} {why}'); continue
        rt = _object_type(path, revision)
        if rt is None: reasons.append(f'{ref}: target revision not found in {p.get("repo")}'); continue
        if rt != 'commit': reasons.append(f'{ref}: target revision is a {rt}, not a commit'); continue
        mt = _object_type(path, mc)
        if mt is not None and mt != 'commit': reasons.append(f'{ref}: merge commit {mc} is a {mt}, not a commit'); continue
        code = _git(path, 'merge-base', '--is-ancestor', mc, revision)
        if code == 1: reasons.append(f'{ref}: merge commit {mc} not contained in target revision')
        elif code != 0: reasons.append(f'{ref}: merge ancestry check failed')
    return reasons


def release_readiness(analysis, required, ci=(), evidence=None, revision=None, snapshot=None, required_checks=None, links=None):
    """Ready only when every piece of release evidence is bound to ONE immutable target `revision` (full commit SHA):
    - `snapshot` must be the exact snapshot the analysis consumed (`analysis.snapshot_digest`, see contracts.snapshot_digest);
    - completion comes from that snapshot (`completed`; canceled is rejected); the implementing PRs come ONLY from the operator's
      release link map `links` (see `release_links`): each mapped (repo, number) must be a merged PR in the snapshot whose
      `merge_commit` is a commit contained in `revision` (`git merge-base --is-ancestor`). PR free text and caller booleans are
      never evidence;
    - every canonical gate (v0.5 assessment + mission + declared profile, see `canonical_gates`) passed at `revision`;
    - CI: every check in the explicit `required_checks` inventory has a latest run (UTC-chronological, see `ci_time`) on
      `revision` that passed; runs on other SHAs never count, and any check whose latest run on `revision` failed also blocks.
    Missing, malformed, divergent or legacy input is never success and never raises.
    evidence = {issue: {'profile'?: <quality-policy profile>, 'gates': {gate: {'status': 'pass', 'revision': sha}}}}
    ci = [{'name', 'status', 'at': timezone-aware ISO-8601 | epoch seconds, 'sha'}]"""
    profiles = json.loads((ROOT / 'contracts/quality-policy.json').read_text())['profiles']
    reasons = []
    bound = immutable_revision(revision)
    if revision is None: reasons.append('target revision not declared')
    elif not bound: reasons.append('target revision is not an immutable full commit SHA')
    readiness = analysis.get('readiness') if isinstance(analysis, dict) else None
    if not isinstance(readiness, list): return {'ready': False, 'revision': revision, 'reasons': reasons + ['analysis malformed']}
    status = {r.get('id'): r.get('status') for r in readiness if isinstance(r, dict)}
    if not isinstance(snapshot, dict): reasons.append('no snapshot: completion and merge not verifiable'); snapshot = None
    else:
        expected = analysis.get('snapshot_digest')
        try: actual = contracts.snapshot_digest(snapshot)
        except (TypeError, ValueError): actual = None
        if not isinstance(expected, str): reasons.append('analysis carries no snapshot digest (re-run analyze)'); snapshot = None
        elif actual != expected: reasons.append('snapshot digest differs from the one the analysis consumed'); snapshot = None
    recomputed = None
    if snapshot is not None:
        bad = snapshot_shape(snapshot) or snapshot_uniqueness(snapshot)
        if bad: reasons += bad; snapshot = None  # malformed or ambiguous snapshot: no completion/merge/gate decision is taken from it
    if snapshot is not None:
        try: recomputed = pipeline.assess_all(snapshot['issues'])
        except (KeyError, TypeError, AttributeError, ValueError): reasons.append('snapshot issues malformed, gates not recomputable'); snapshot = None
    if evidence is not None and not isinstance(evidence, dict): reasons.append('evidence malformed'); evidence = {}
    evidence = evidence or {}
    if not isinstance(required, (list, tuple)) or not all(isinstance(i, str) for i in required): reasons.append('required issues malformed'); required = []
    link_map, why = release_links(links, required); reasons += why
    for i in required:
        if status.get(i) != 'closed': reasons.append(f'{i}: unknown issue' if i not in status else f'{i}: {status[i]}'); continue
        if snapshot is not None and i in link_map: reasons += _provenance(i, snapshot, revision, bound, link_map[i])
        ev = evidence.get(i) if isinstance(evidence.get(i), dict) else {}
        gates, why = canonical_gates(analysis, i, ev.get('profile'), profiles, recomputed); reasons += why
        given = ev.get('gates') if isinstance(ev.get('gates'), dict) else {}
        for g in sorted(gates):
            st, rev = _gate(given.get(g))
            if st != 'pass': reasons.append(f'{i}: gate {g} not passed')
            elif rev is None: reasons.append(f'{i}: gate {g} not bound to a revision')
            elif bound and rev != revision: reasons.append(f'{i}: gate {g} passed on another revision')
    runs, bad = _ci_runs(ci); reasons += bad
    if not runs: reasons.append('no CI results')
    on_target, last_t, tied = {}, {}, set()
    for c in runs:
        if not (bound and c.get('sha') == revision): continue
        n = c['name']
        if last_t.get(n) == c['_t'] and on_target[n] != c['status']: tied.add(n)  # same instant, different verdicts
        elif last_t.get(n) != c['_t']: tied.discard(n)
        on_target[n], last_t[n] = c['status'], c['_t']
    for n in sorted(tied): reasons.append(f'ci {n}: conflicting runs at the same time on target revision'); on_target[n] = 'ambiguous'
    if not isinstance(required_checks, (list, tuple)) or not required_checks or not all(isinstance(n, str) and n for n in required_checks):
        reasons.append('required CI checks not declared (explicit inventory needed)'); required_checks = []
    for n in sorted(set(required_checks)):
        if n not in on_target: reasons.append(f'ci {n}: no run on target revision')
        elif on_target[n] != 'pass': reasons.append(f'ci {n}: {on_target[n]}')
    reasons += [f'ci {n} (not required): {s}' for n, s in sorted(on_target.items()) if n not in required_checks and s != 'pass']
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


def health_report(analysis, ci=(), release_required=(), evidence=None, revision=None, snapshot=None, required_checks=None, links=None):
    alerts = ([{'kind': 'blocked', 'subject': b['id'], 'detail': b['reasons']} for b in blocked(analysis)]
              + [{'kind': 'divergence:' + f['kind'], 'subject': f.get('issue') or f.get('pr') or '?', 'detail': [f['severity']]} for f in analysis['reconciliation']['findings']]
              + [{'kind': r['kind'], 'subject': r['name'], 'detail': []} for r in regressions(ci)]
              + [{'kind': 'dependency_cycle', 'subject': ','.join(c), 'detail': []} for c in analysis['graph']['cycles']])
    return {'alerts': alerts, 'counts': analysis['counts'], 'reconciliation_counts': analysis['reconciliation']['counts'],
            'release': release_readiness(analysis, release_required, ci, evidence, revision, snapshot, required_checks, links),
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
    ap.add_argument('--snapshot', help='normalized v0.5 snapshot the analysis was built from (completion/merge provenance)')
    ap.add_argument('--required-check', action='append', default=None, help='required CI check name (trusted inventory); repeatable')
    ap.add_argument('--links', help='operator release link map JSON [{"issue", "repo", "number"}] (not authenticated)')
    a = ap.parse_args()
    try: analysis = json.loads(Path(a.analysis).read_text())
    except (OSError, ValueError) as e:
        print(json.dumps({'release': {'ready': False, 'revision': a.revision, 'reasons': [f'analysis unreadable: {type(e).__name__}']}}, indent=2)); raise SystemExit(1)
    unreadable = []
    def load(f, label):
        if not f: return None
        try: return json.loads(Path(f).read_text())
        except (OSError, ValueError) as e: unreadable.append(f'{label} unreadable: {type(e).__name__}'); return None
    ci = load(a.ci, 'ci')
    try:
        rep = health_report(analysis, () if ci is None else ci, a.release_required, load(a.evidence, 'evidence'), a.revision,
                            load(a.snapshot, 'snapshot'), a.required_check, load(a.links, 'links'))
    except (KeyError, TypeError, AttributeError, ValueError) as e:  # analysis not in the v0.5 shape: report, never pass
        print(json.dumps({'release': {'ready': False, 'revision': a.revision, 'reasons': unreadable + [f'analysis malformed: {type(e).__name__}']}}, indent=2))
        raise SystemExit(1)
    if unreadable: rep['release'] = {**rep['release'], 'ready': False, 'reasons': unreadable + rep['release']['reasons']}
    if a.seen: rep['alerts'] = new_alerts(rep['alerts'], a.seen)
    print(json.dumps(rep, indent=2))


if __name__ == '__main__': main()
