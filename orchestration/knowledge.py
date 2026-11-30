#!/usr/bin/env python3
"""v0.7 Knowledge Intelligence: lexical, offline and read-only over JSONL knowledge records.

Separates facts, hypotheses and approved decisions; flags duplicate, contradictory and obsolete records; records failure
patterns, strategies and model efficacy; proposes (never applies) improvements. No embeddings, no external services, and
no automatic change to policies, AGENTS.md, skills or security instructions.
"""
import argparse
import json
import re
from datetime import timezone
from pathlib import Path

KINDS = ('fact', 'hypothesis', 'decision')
STATUSES = ('active', 'superseded', 'obsolete')
STOP = frozenset('a an the of to in on for and or is are was were be by with at as it this that from not no do does'.split())
DUP_THRESHOLD = 0.8
PATTERN_MIN = 2
TARGETS = ('skill', 'agents_md', 'runbook')


def tokens(text):
    return {t for t in re.findall(r'[a-z0-9_]+', text.lower()) if t not in STOP and len(t) > 1}


def jaccard(a, b):
    ta, tb = tokens(a), tokens(b)
    return len(ta & tb) / len(ta | tb) if ta | tb else 0.0


def _utc(text):
    from datetime import datetime, timezone
    d = datetime.fromisoformat(text.replace('Z', '+00:00'))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def record_errors(r, known_ids=()):
    """Facts and decisions need evidence; decisions also need an approver and traceable fact references."""
    errors = [f'missing {k}' for k in ('id', 'kind', 'text', 'status', 'created_at') if k not in r]
    if errors: return errors
    for f in ('created_at', 'reconfirmed_at'):
        if r.get(f) is not None:
            try: _utc(r[f])
            except (ValueError, AttributeError): errors.append(f'{f} is not an ISO timestamp')
    if r['kind'] not in KINDS: errors.append('invalid kind')
    if r['status'] not in STATUSES: errors.append('invalid status')
    if r['kind'] in ('fact', 'decision') and not r.get('evidence_ref'): errors.append(f"{r['kind']} requires evidence_ref")
    if r['kind'] == 'decision':
        if not r.get('approved_by'): errors.append('decision requires approved_by')
        refs = r.get('based_on') or []
        if not refs: errors.append('decision requires based_on')
        errors += [f'based_on {x} not found' for x in refs if x not in known_ids]
    if r['kind'] == 'hypothesis' and r.get('approved_by'): errors.append('hypothesis cannot carry approval')
    return errors


def load(path):
    p = Path(path)
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def append(path, rec):
    known = {r['id'] for r in load(path)}
    errors = record_errors(rec, known) + (['duplicate id'] if rec.get('id') in known else [])
    if errors: raise ValueError('; '.join(errors))
    with Path(path).open('a') as f: f.write(json.dumps(rec, sort_keys=True) + '\n')


def retrieve(records, mission, limit=5):
    """Mission-oriented recall: active records ranked by lexical overlap with the mission; approved decisions break ties."""
    mt, scored = tokens(mission), []
    for r in records:
        if r['status'] != 'active': continue
        rt = tokens(r['text'] + ' ' + ' '.join(r.get('tags', [])))
        overlap = len(mt & rt)
        if overlap: scored.append((-overlap, r['kind'] != 'decision', r['id'], r))
    return [{'id': r['id'], 'kind': r['kind'], 'score': -s} for s, _, _, r in sorted(scored, key=lambda x: x[:3])[:limit]]


def find_duplicates(records):
    act = [r for r in records if r['status'] == 'active']
    return [(a['id'], b['id']) for i, a in enumerate(act) for b in act[i + 1:]
            if a['kind'] == b['kind'] and jaccard(a['text'], b['text']) >= DUP_THRESHOLD]


def find_contradictions(records):
    """Active records on the same subject asserting different values."""
    by, out = {}, []
    for r in records:
        if r['status'] == 'active' and r.get('subject') is not None and r['kind'] != 'hypothesis': by.setdefault(r['subject'], []).append(r)
    for subject, g in sorted(by.items()):
        values = {json.dumps(r.get('value'), sort_keys=True) for r in g}
        if len(values) > 1: out.append({'subject': subject, 'ids': sorted(r['id'] for r in g)})
    return out


def find_obsolete(records, now, max_age_days=90):
    """Active records superseded by another record or older than max_age_days without reconfirmation (ISO dates, UTC)."""
    now = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    ids = {r['id']: r for r in records}
    out = []
    for r in records:
        if r['status'] != 'active': continue
        sup = r.get('superseded_by')
        if sup and sup in ids: out.append({'id': r['id'], 'why': f'superseded by {sup}'}); continue
        seen = _utc(r.get('reconfirmed_at') or r['created_at'])
        if (now - seen).days > max_age_days: out.append({'id': r['id'], 'why': f'not reconfirmed for over {max_age_days} days'})
    return out


def failure_patterns(events):
    """events: [{'kind':'failure','signature','task_id'}]. A pattern is a signature seen on distinct tasks at least PATTERN_MIN times."""
    sig = {}
    for e in events:
        if e['kind'] == 'failure': sig.setdefault(e['signature'], set()).add(e['task_id'])
    return [{'signature': s, 'tasks': sorted(t), 'count': len(t)} for s, t in sorted(sig.items()) if len(t) >= PATTERN_MIN]


def successful_strategies(events):
    """Strategies tied to accepted outcomes; a strategy also seen in failures is reported with both counts."""
    st = {}
    for e in events:
        if e['kind'] in ('success', 'failure') and e.get('strategy'):
            s = st.setdefault(e['strategy'], {'success': 0, 'failure': 0}); s[e['kind']] += 1
    return [{'strategy': k, **v} for k, v in sorted(st.items()) if v['success'] > 0]


def model_efficacy(ledger_rows):
    """Acceptance and rework history per model from ledger rows; no ranking without data."""
    out = {}
    for r in ledger_rows:
        m = out.setdefault(r['model'], {'entries': 0, 'accepted': 0, 'rejected': 0, 'rework_cycles': 0})
        m['entries'] += 1
        if r['outcome'] in ('accepted', 'rejected'): m[r['outcome']] += 1
        m['rework_cycles'] += r['rework_cycles'] or 0
    for m in out.values():
        done = m['accepted'] + m['rejected']
        m['acceptance_rate'] = m['accepted'] / done if done else None
    return out


def recommendations(patterns, target_map=None):
    """Proposals only. Each names a target artifact class and is marked as requiring human review; none is applied."""
    target_map = target_map or {}
    return [{'signature': p['signature'], 'target': target_map.get(p['signature'], 'runbook'),
             'proposal': f"document a check or step that prevents '{p['signature']}' (seen on {p['count']} tasks)",
             'evidence_tasks': p['tasks'], 'auto_apply': False, 'requires_review': True} for p in patterns]


def feedback_record(review, record_id, now_iso):
    """Execution+review feedback loop: a failed review becomes a hypothesis, a passed one a fact with its evidence."""
    if review['status'] == 'passed':
        return {'id': record_id, 'kind': 'fact', 'text': review['summary'], 'status': 'active', 'created_at': now_iso,
                'evidence_ref': review['evidence_ref'], 'tags': review.get('tags', [])}
    return {'id': record_id, 'kind': 'hypothesis', 'text': review['summary'], 'status': 'active', 'created_at': now_iso,
            'tags': review.get('tags', [])}


def trace(records, decision_id):
    """Decision lineage: the decision, its approver and the records it rests on, recursively."""
    by, seen, order = {r['id']: r for r in records}, set(), []
    def walk(i):
        if i in seen or i not in by: return
        seen.add(i); order.append(i)
        for b in by[i].get('based_on') or []: walk(b)
    walk(decision_id)
    return [{'id': i, 'kind': by[i]['kind'], 'approved_by': by[i].get('approved_by'), 'evidence_ref': by[i].get('evidence_ref')} for i in order]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('retrieve'); r.add_argument('store'); r.add_argument('mission'); r.add_argument('--limit', type=int, default=5)
    h = sub.add_parser('health'); h.add_argument('store'); h.add_argument('--now', required=True)
    t = sub.add_parser('trace'); t.add_argument('store'); t.add_argument('decision_id')
    a = p.parse_args()
    recs = load(a.store)
    if a.cmd == 'retrieve': out = retrieve(recs, a.mission, a.limit)
    elif a.cmd == 'trace': out = trace(recs, a.decision_id)
    else:
        from datetime import datetime
        out = {'duplicates': find_duplicates(recs), 'contradictions': find_contradictions(recs),
               'obsolete': find_obsolete(recs, datetime.fromisoformat(a.now.replace('Z', '+00:00')))}
    print(json.dumps(out, indent=2))


if __name__ == '__main__': main()
