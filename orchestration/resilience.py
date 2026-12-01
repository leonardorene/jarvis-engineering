#!/usr/bin/env python3
"""Offline resilience helpers: hash-chained checkpoints, worktree isolation, ownership conflicts, orphan recovery.

Advisory only: roles are signals, not locks. Nothing here stops a running agent from writing.
"""
import argparse
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

from validate import validate_handoff

MAX_CHECKPOINT_FILE_BYTES = 1_048_576


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _digest(entry):
    body = {k: v for k, v in entry.items() if k != 'entry_sha256'}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def load_chain(path):
    path = Path(path)
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def _checkpoint_target(root, rel):
    path, root = Path(rel), Path(root).resolve()
    if not rel or path.is_absolute() or '..' in path.parts:
        raise ValueError(f'unsafe checkpoint path: {rel}')
    target = root / path
    if not target.resolve().is_relative_to(root):
        raise ValueError(f'checkpoint path escapes root: {rel}')
    return target


def verify_chain(entries, root=None):
    """Check sequence, links, digests and one task; with root, also the latest entry's file hashes."""
    errors, prev = [], None
    for i, e in enumerate(entries, 1):
        if e.get('seq') != i: errors.append(f'entry {i}: sequence gap')
        if e.get('prev_sha256') != prev: errors.append(f'entry {i}: broken link')
        if e.get('entry_sha256') != _digest(e): errors.append(f'entry {i}: digest mismatch')
        if e.get('task_id') != entries[0].get('task_id'): errors.append(f'entry {i}: task changed')
        prev = e.get('entry_sha256')
    if root and entries:
        for rel, digest in entries[-1]['files'].items():
            try: target = _checkpoint_target(root, rel)
            except ValueError as exc:
                errors.append(str(exc)); continue
            if not target.is_file(): errors.append(f'{rel}: missing')
            elif sha256_file(target) != digest: errors.append(f'{rel}: changed since checkpoint')
    return errors


def append_checkpoint(chain_path, task_id, root, rel_files, note, git_head=None, now=None):
    entries = load_chain(chain_path)
    errors = verify_chain(entries)
    if errors: raise ValueError('refusing to extend a broken chain: ' + '; '.join(errors))
    if entries and entries[0]['task_id'] != task_id: raise ValueError('task differs from chain')
    contents = {}
    for rel in sorted(rel_files):
        target = _checkpoint_target(root, rel)
        if target.stat().st_size > MAX_CHECKPOINT_FILE_BYTES: raise ValueError(f'checkpoint file too large: {rel}')
        contents[rel] = base64.b64encode(target.read_bytes()).decode('ascii')
    entry = {'seq': len(entries) + 1, 'task_id': task_id, 'prev_sha256': entries[-1]['entry_sha256'] if entries else None,
             'created_at': (now or datetime.now(timezone.utc)).isoformat(), 'git_head': git_head, 'note': note,
             'files': {rel: hashlib.sha256(base64.b64decode(contents[rel])).hexdigest() for rel in sorted(rel_files)},
             'contents': contents}
    entry['entry_sha256'] = _digest(entry)
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(chain_path, flags, 0o600)
    with os.fdopen(fd, 'a') as f:
        os.fchmod(f.fileno(), 0o600)
        f.write(json.dumps(entry, sort_keys=True) + '\n'); f.flush(); os.fsync(f.fileno())
    return entry


def restore_checkpoint(entries, root, expected_sha256):
    """Restore only from a hash-chain tip whose independently retained digest matches."""
    errors = verify_chain(entries)
    if errors or not entries: raise ValueError('invalid checkpoint: ' + '; '.join(errors or ['empty chain']))
    tip = entries[-1]
    if tip.get('entry_sha256') != expected_sha256: raise ValueError('checkpoint anchor mismatch')
    root = Path(root).resolve()
    pending = []
    for rel, digest in tip['files'].items():
        if rel not in tip.get('contents', {}):
            raise ValueError(f'unsafe or missing checkpoint content: {rel}')
        data = base64.b64decode(tip['contents'][rel], validate=True)
        if hashlib.sha256(data).hexdigest() != digest: raise ValueError(f'checkpoint content hash mismatch: {rel}')
        target = _checkpoint_target(root, rel)
        pending.append((rel, target, data))
    restored = []
    for rel, target, data in pending:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix='.jarvis-restore-', dir=target.parent)
        try:
            with os.fdopen(fd, 'wb') as file:
                file.write(data); file.flush(); os.fsync(file.fileno())
            os.replace(temp_name, target); restored.append(rel)
        finally:
            if os.path.exists(temp_name): os.unlink(temp_name)
    return restored


def ownership_conflicts(claims):
    """claims: [{'role','scope','agent','worktree'?}]. Same role, scope or worktree held by different agents conflicts."""
    errors = []
    for key in ('role', 'scope', 'worktree'):
        seen = {}
        for c in claims:
            if c.get(key) is None: continue
            if seen.setdefault(c[key], c['agent']) != c['agent']:
                errors.append(f'{key} {c[key]!r} held by more than one agent')
    return errors


def can_claim(claims, new):
    return ownership_conflicts(claims + [new])


def _git(path, *args):
    r = subprocess.run(['git', '-C', str(path), *args], capture_output=True, text=True)
    return r.returncode, r.stdout.strip()


def verify_isolated_worktree(path, base_commit, old_path):
    """Successor workspace must be its own worktree/clone on its own branch, clean, and built on the checkpoint commit."""
    errors = []
    real = os.path.realpath(path)
    rc, top = _git(path, 'rev-parse', '--show-toplevel')
    if rc or os.path.realpath(top) != real: return ['successor is not a git worktree root']
    old = os.path.realpath(old_path)
    if real == old or real.startswith(old + os.sep) or old.startswith(real + os.sep):
        errors.append('successor path overlaps the previous owner path')
    if os.path.isdir(old):
        if _git(path, 'rev-parse', '--absolute-git-dir')[1] == _git(old, 'rev-parse', '--absolute-git-dir')[1]:
            errors.append('successor shares the previous owner git dir')
        if _git(path, 'rev-parse', '--abbrev-ref', 'HEAD')[1] == _git(old, 'rev-parse', '--abbrev-ref', 'HEAD')[1]:
            errors.append('successor is on the previous owner branch')
    if _git(path, 'merge-base', '--is-ancestor', base_commit, 'HEAD')[0]:
        errors.append('successor HEAD does not contain the checkpoint commit')
    if _git(path, 'status', '--porcelain')[1]: errors.append('successor worktree is not clean')
    return errors


DRILL_MARKER = '.jarvis-drill'


def _drill_dir(path):
    path = Path(path)
    if not (path.is_dir() and (path / DRILL_MARKER).is_file()):
        raise ValueError(f'refusing to change permissions: {path} lacks the {DRILL_MARKER} marker of a disposable drill directory')
    return path


def protect_tree(path):
    """Remove write bits under a marked disposable drill directory (excluding .git) and return the original modes.

    chmod is a reversible convenience, NOT a security barrier: an agent running as the same user can chmod it back.
    """
    root = _drill_dir(path)
    originals = {}
    for p in [root, *root.rglob('*')]:
        if '.git' in p.parts and p != root: continue
        mode = p.stat().st_mode & 0o7777
        originals[str(p)] = mode
        os.chmod(p, mode & ~0o222)
    return originals


def restore_tree(path, originals):
    root = _drill_dir(path)
    for name, mode in sorted(originals.items(), key=lambda kv: len(kv[0])):
        if Path(name) == root or root in Path(name).parents: os.chmod(name, mode)


def partial_preserved(partial_text, final_text):
    """Every non-blank line of the partial work must appear unchanged, in order, in the final file."""
    lines = iter(final_text.splitlines())
    return all(any(line == f for f in lines) for line in partial_text.splitlines() if line.strip())


def write_protected(old_path):
    """OS-level check that the current user cannot write the previous owner's tree (directories and files).

    Verifies the permission bits for this user only; root, other users and agents running under another account are not covered.
    """
    root = Path(old_path)
    if not root.is_dir(): return False
    return not any(os.access(p, os.W_OK) for p in [root, *root.rglob('*')] if '.git' not in p.parts or p == root)


def _result(decision, released, valid, reasons, worktree=False, write=False):
    return {'decision': decision, 'previous_role_released': released, 'transfer_contract_valid': valid,
            'worktree_isolated': worktree, 'write_permission_isolated': write, 'reasons': reasons}


def recovery_plan(chain, holder, claims, successor_path=None, old_path=None, handoff=None, mission=None):
    """Decide how a task may resume. Fails closed.

    handoff: (previous_execution, current_execution, transfer_record) for the standard path; the contract is only
    reported valid when validate_handoff accepts it. Orphan recovery never validates a transfer.
    The checkpoint chain, both execution records, the transfer and the holder must all name the same task and owner.
    Chain file hashes are checked against the recovered workspace before any continuation.
    """
    errors = verify_chain(chain)
    if errors or not chain: return _result('blocked', False, False, errors or ['no checkpoint'])
    if successor_path:
        drift = verify_chain(chain, successor_path)
        if drift: return _result('blocked', False, False, ['recovered files do not match checkpoint'] + drift)
    held = any(c['agent'] == holder['agent'] for c in claims)
    if handoff:
        prev, cur, transfer = handoff
        task = chain[0]['task_id']
        bound = [prev['task']['id'], cur['task']['id']] + ([transfer['task_id']] if transfer else [])
        if any(t != task for t in bound): return _result('blocked', False, False, ['records belong to a different task than the checkpoint chain'])
        if prev['ownership']['executor_id'] != holder['agent']: return _result('blocked', False, False, ['previous owner in handoff is not the holder'])
        if transfer and transfer['previous_agent_id'] != holder['agent']: return _result('blocked', False, False, ['transfer previous agent is not the holder'])
    if holder.get('available') and held:
        return _result('request_release', False, False, ['holder is reachable: ask it to relinquish its own claim, then re-list roles'])
    if not held:
        if not successor_path: return _result('blocked', True, False, ['role absent, but no recovered workspace to verify against checkpoint'])
        if not handoff: return _result('blocked', True, False, ['role absent is not enough: full transfer contract validation required'])
        problems = validate_handoff(*handoff, mission=mission)
        if problems: return _result('blocked', True, False, ['transfer contract invalid'] + problems)
        return _result('transfer', True, True, ['role released and transfer contract validated'])
    reasons = ['holder unavailable and still holds its role: standard transfer cannot be validated']
    if not (successor_path and old_path): return _result('blocked', False, False, reasons + ['no isolated successor workspace supplied'])
    iso = verify_isolated_worktree(successor_path, chain[-1]['git_head'], old_path)
    if iso: return _result('blocked', False, False, reasons + iso)
    if not write_protected(old_path):
        return _result('blocked', False, False, reasons + ['worktree is isolated, but the previous owner can still write: write isolation not enforced'], worktree=True)
    return _result('proceed_isolated', False, False, reasons + ['isolated worktree and previous owner tree write-protected for this user; reconcile old owner output only after review'], True, True)



CONTINUITY_STATES = {'pending', 'running', 'suspended', 'uncertain', 'passed', 'failed', 'blocked', 'waived', 'not_applicable'}


def continuity_errors(plan, acceptance_count, mission_scope):
    """Validate a versioned acceptance/activity graph before any work is admitted."""
    from intel import graph

    errors = []
    if not isinstance(plan, dict) or plan.get('version') != '1.0':
        return ['continuity plan: unsupported or missing version']
    criteria = plan.get('criteria')
    activities = plan.get('activities')
    if not isinstance(criteria, list) or not isinstance(activities, list):
        return ['continuity plan: criteria and activities must be lists']
    criterion_ids = [c.get('id') for c in criteria if isinstance(c, dict)]
    if len(criterion_ids) != len(criteria) or len(set(criterion_ids)) != len(criteria):
        errors.append('continuity plan: invalid or duplicate criterion id')
    indexes = [c.get('acceptance_index') for c in criteria]
    if any(not isinstance(i, int) or isinstance(i, bool) or i < 0 or i >= acceptance_count for i in indexes):
        errors.append('continuity plan: acceptance index out of range')
    if len(set(indexes)) != len(indexes) or set(indexes) != set(range(acceptance_count)):
        errors.append('continuity plan: every acceptance criterion must map exactly once')
    ids = [a.get('id') for a in activities if isinstance(a, dict)]
    if len(ids) != len(activities) or not ids or len(set(ids)) != len(ids):
        errors.append('continuity plan: invalid, empty or duplicate activity id')
        return errors
    known = set(ids)
    deps = {}
    used_criteria = set()
    allowed_scope = set(mission_scope)
    for activity in activities:
        aid = activity.get('id')
        dependencies = activity.get('depends_on')
        refs = activity.get('criteria')
        scopes = activity.get('scope')
        if not isinstance(dependencies, list) or len(dependencies) != len(set(dependencies)):
            errors.append(f'continuity plan: invalid dependencies for {aid}')
            dependencies = []
        if any(dep not in known for dep in dependencies):
            errors.append(f'continuity plan: unknown dependency for {aid}')
        if aid in dependencies:
            errors.append(f'continuity plan: self dependency for {aid}')
        deps[aid] = set(dependencies)
        if not isinstance(refs, list) or len(refs) != len(set(refs)) or any(ref not in criterion_ids for ref in refs):
            errors.append(f'continuity plan: invalid acceptance references for {aid}')
        else:
            used_criteria.update(refs)
        if not isinstance(scopes, list) or any(not isinstance(scope, str) or scope not in allowed_scope for scope in scopes):
            errors.append(f'continuity plan: activity scope exceeds mission scope for {aid}')
    if used_criteria != set(criterion_ids):
        errors.append('continuity plan: every criterion must have an activity')
    order, cycles = graph.topological_order(deps)
    if cycles:
        errors.append('continuity plan: dependency cycle')
    if set(order) | set(cycles) != known:
        errors.append('continuity plan: dependencies could not be ordered')
    return errors


def continuity_failures(failures):
    """Group shared root causes while retaining every occurrence and affected activity."""
    groups = {}
    for failure in failures:
        key = failure.get('root_cause') or failure.get('fingerprint')
        if not key:
            key = failure_fingerprint(failure)
        group = groups.setdefault(key, {'root_cause': key, 'occurrences': [], 'activities': set(), 'criteria': set()})
        group['occurrences'].append(failure)
        group['activities'].add(failure.get('activity_id'))
        group['criteria'].update(failure.get('criteria', []))
    return [
        {'root_cause': key, 'occurrences': sorted(group['occurrences'], key=lambda x: (x.get('attempt', 0), x.get('id', ''))),
         'activities': sorted(x for x in group['activities'] if x is not None), 'criteria': sorted(group['criteria'])}
        for key, group in sorted(groups.items())
    ]


def failure_fingerprint(failure):
    """Fingerprint stable failure fields only; raw output and secrets never enter the digest."""
    import hashlib
    import json

    fields = {key: failure.get(key) for key in ('category', 'phase', 'environment', 'symptom') if failure.get(key) is not None}
    return hashlib.sha256(json.dumps(fields, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def retry_admission(failures, activity_id, round_id, repaired_ref=None, global_stop=False, claims=()):
    """Permit one evidence-backed retry, bound to the failed attempt's round."""
    if global_stop:
        return {'decision': 'defer', 'attempt': None, 'why': 'global stop'}
    prior = [f for f in failures if f.get('activity_id') == activity_id]
    if not prior:
        return {'decision': 'defer', 'attempt': None, 'why': 'failed activity has no failure evidence'}
    rounds = {f.get('round_id') for f in prior}
    if len(rounds) != 1 or round_id not in rounds:
        return {'decision': 'circuit_open', 'attempt': None, 'why': 'retry round is not bound to the recorded failure'}
    attempts = sorted({f.get('attempt', 0) for f in prior if isinstance(f.get('attempt'), int)})
    if not attempts:
        return {'decision': 'defer', 'attempt': None, 'why': 'failure attempt is missing'}
    if max(attempts) >= 2:
        return {'decision': 'circuit_open', 'attempt': None, 'why': 'retry limit reached for this activity'}
    # The claim is written before work starts. Count an admitted retry even if no
    # follow-up snapshot has been recorded yet, so concurrent keys cannot race it.
    retry_claims = [c for c in claims if c.get('activity_id') == activity_id and c.get('attempt', 0) > max(attempts)]
    if retry_claims:
        return {'decision': 'circuit_open', 'attempt': None, 'why': 'retry already claimed; record its result before another attempt'}
    refs = {f.get('repair_ref') for f in prior}
    if not isinstance(repaired_ref, str) or not repaired_ref.strip() or repaired_ref in refs:
        return {'decision': 'defer', 'attempt': None, 'why': 'new repair evidence required'}
    return {'decision': 'admit', 'attempt': max(attempts) + 1, 'why': 'new repair evidence recorded'}


def continuity_snapshot_errors(plan, snapshot, mission_scope, mission_digest, claims=()):
    """Validate a journal snapshot against the canonical mission and its evidence."""
    errors = []
    if not isinstance(snapshot, dict):
        return ['continuity snapshot: expected object']
    from validate import validate
    schema_errors = validate('continuity_snapshot', snapshot)
    if schema_errors: return ['continuity snapshot schema: ' + error for error in schema_errors]
    errors += continuity_errors(plan, len(plan.get('criteria', [])), mission_scope)
    if snapshot.get('suspended') and not (snapshot.get('checkpoint_ref') and snapshot.get('checkpoint_digest')):
        errors.append('continuity snapshot: suspension requires checkpoint reference and digest')
    digest = snapshot.get('checkpoint_digest')
    if digest is not None and (not isinstance(digest, str) or len(digest) != 64 or any(ch not in '0123456789abcdef' for ch in digest)):
        errors.append('continuity snapshot: checkpoint digest must be a 64-character SHA-256 value')
    activities = snapshot.get('activities')
    if not isinstance(activities, list):
        return ['continuity snapshot: activities must be a list']
    ids = [a.get('id') for a in activities if isinstance(a, dict)]
    expected = {a['id'] for a in plan.get('activities', [])}
    if len(ids) != len(activities) or len(ids) != len(set(ids)) or set(ids) != expected:
        errors.append('continuity snapshot: activity inventory differs from mission plan')
    if snapshot.get('plan_version') != plan.get('version'):
        errors.append('continuity snapshot: plan version differs from mission')
    if snapshot.get('mission_digest') != mission_digest:
        errors.append('continuity snapshot: mission digest differs from canonical mission')
    evidence = snapshot.get('evidence')
    if not isinstance(evidence, list):
        errors.append('continuity snapshot: evidence inventory must be a list')
        evidence = []
    observed = {item.get('ref') for item in evidence if isinstance(item, dict) and item.get('status') == 'observed' and isinstance(item.get('ref'), str) and item.get('ref')}
    states = {}
    failures = snapshot['failures']
    for failure in failures:
        if failure['evidence_ref'] not in observed:
            errors.append(f"continuity snapshot: failure {failure['id']} lacks observed evidence")
    for activity in activities:
        if not isinstance(activity, dict):
            continue
        aid, status, attempt = activity.get('id'), activity.get('status'), activity.get('attempt')
        states[aid] = activity
        if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 0:
            errors.append(f'continuity snapshot: {aid} has invalid attempt')
        if isinstance(attempt, int) and attempt > 1 and status in ('running', 'passed', 'failed'):
            claim = next((c for c in claims if c.get('activity_id') == aid and c.get('attempt') == attempt), None)
            if not claim or claim.get('repair_ref') not in observed:
                errors.append(f'continuity snapshot: retry attempt for {aid} lacks an admitted claim and observed repair evidence')
        if status in ('passed', 'failed', 'waived', 'not_applicable'):
            ref = activity.get('evidence_ref')
            if not isinstance(ref, str) or ref not in observed:
                errors.append(f'continuity snapshot: {aid} terminal state lacks observed evidence')
        if status == 'failed' and not any(f['activity_id'] == aid and f['attempt'] == attempt for f in failures):
            errors.append(f'continuity snapshot: {aid} failed state lacks a failure record')
    by_id = {a['id']: a for a in plan.get('activities', [])}
    if any(blocker['activity_id'] not in expected for blocker in snapshot['local_blockers']):
        errors.append('continuity snapshot: local blocker references unknown activity')
    for aid, activity in states.items():
        if activity.get('status') in ('running', 'passed') and any(states.get(dep, {}).get('status') not in ('passed', 'waived', 'not_applicable') for dep in by_id.get(aid, {}).get('depends_on', [])):
            errors.append(f'continuity snapshot: {aid} advanced before dependencies')
    blocked = {b.get('activity_id') for b in snapshot.get('local_blockers', []) if isinstance(b, dict)}
    changed = True
    while changed:
        changed = False
        for item in plan.get('activities', []):
            if item['id'] not in blocked and any(dep in blocked for dep in item.get('depends_on', [])):
                blocked.add(item['id']); changed = True
    if any(states.get(aid, {}).get('status') in ('running', 'passed') for aid in blocked):
        errors.append('continuity snapshot: local blocker descendant is active or passed')
    if (snapshot.get('global_blockers') or snapshot.get('suspended')) and any(a.get('status') == 'running' for a in activities if isinstance(a, dict)):
        errors.append('continuity snapshot: global stop contains a running activity')
    return errors


def continuity_snapshot_transition_errors(previous, current):
    """Reject rollback and prevent terminal completed work from being reopened."""
    old = {a['id']: a for a in previous.get('activities', []) if isinstance(a, dict) and 'id' in a}
    new = {a['id']: a for a in current.get('activities', []) if isinstance(a, dict) and 'id' in a}
    errors = []
    terminal = {'passed', 'waived', 'not_applicable'}
    rank = {'pending': 0, 'running': 1, 'blocked': 2, 'suspended': 2, 'uncertain': 2, 'failed': 3,
            'passed': 4, 'waived': 4, 'not_applicable': 4}
    for aid, before in old.items():
        after = new.get(aid)
        if after is None:
            errors.append(f'continuity snapshot: activity removed: {aid}'); continue
        old_attempt, new_attempt = before.get('attempt', 0), after.get('attempt', 0)
        old_status, new_status = before.get('status'), after.get('status')
        if isinstance(new_attempt, int) and isinstance(old_attempt, int) and new_attempt < old_attempt:
            errors.append(f'continuity snapshot: attempt moved backwards for {aid}')
        if old_status in terminal and (new_status != old_status or new_attempt != old_attempt):
            errors.append(f'continuity snapshot: completed activity is immutable: {aid}')
        elif new_attempt == old_attempt and rank.get(new_status, -1) < rank.get(old_status, -1):
            errors.append(f'continuity snapshot: status moved backwards for {aid}')
        elif old_status == 'failed' and new_attempt > old_attempt and new_status not in ('running', 'passed', 'failed'):
            errors.append(f'continuity snapshot: retry transition is invalid for {aid}')
    return errors

def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('append'); a.add_argument('chain'); a.add_argument('--task', required=True)
    a.add_argument('--root', default='.'); a.add_argument('--note', default=''); a.add_argument('--git-head'); a.add_argument('files', nargs='+')
    v = sub.add_parser('verify'); v.add_argument('chain'); v.add_argument('--root')
    i = sub.add_parser('isolation'); i.add_argument('path'); i.add_argument('--base', required=True); i.add_argument('--old', required=True)
    args = p.parse_args()
    if args.cmd == 'append':
        entry = append_checkpoint(args.chain, args.task, args.root, args.files, args.note, args.git_head)
        print(json.dumps({'seq': entry['seq'], 'entry_sha256': entry['entry_sha256']}))
        return
    errors = verify_chain(load_chain(args.chain), args.root) if args.cmd == 'verify' else verify_isolated_worktree(args.path, args.base, args.old)
    if errors: raise SystemExit('\n'.join(errors))
    print(f'{args.cmd} passed')


if __name__ == '__main__': main()
