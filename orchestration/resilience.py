#!/usr/bin/env python3
"""Offline resilience helpers: hash-chained checkpoints, worktree isolation, ownership conflicts, orphan recovery.

Advisory only: roles are signals, not locks. Nothing here stops a running agent from writing.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _digest(entry):
    body = {k: v for k, v in entry.items() if k != 'entry_sha256'}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def load_chain(path):
    path = Path(path)
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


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
            target = Path(root) / rel
            if not target.is_file(): errors.append(f'{rel}: missing')
            elif sha256_file(target) != digest: errors.append(f'{rel}: changed since checkpoint')
    return errors


def append_checkpoint(chain_path, task_id, root, rel_files, note, git_head=None, now=None):
    entries = load_chain(chain_path)
    errors = verify_chain(entries)
    if errors: raise ValueError('refusing to extend a broken chain: ' + '; '.join(errors))
    if entries and entries[0]['task_id'] != task_id: raise ValueError('task differs from chain')
    entry = {'seq': len(entries) + 1, 'task_id': task_id, 'prev_sha256': entries[-1]['entry_sha256'] if entries else None,
             'created_at': (now or datetime.now(timezone.utc)).isoformat(), 'git_head': git_head, 'note': note,
             'files': {rel: sha256_file(Path(root) / rel) for rel in sorted(rel_files)}}
    entry['entry_sha256'] = _digest(entry)
    with open(chain_path, 'a') as f: f.write(json.dumps(entry, sort_keys=True) + '\n')
    return entry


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


def recovery_plan(chain, holder, claims, successor_path=None, old_path=None):
    """Decide how a task may resume. Never reports an unobserved role release; orphan recovery never validates a transfer."""
    reasons = []
    errors = verify_chain(chain)
    if errors or not chain:
        return {'decision': 'blocked', 'previous_role_released': False, 'transfer_contract_valid': False,
                'reasons': errors or ['no checkpoint']}
    held = any(c['agent'] == holder['agent'] for c in claims)
    if not held:
        return {'decision': 'transfer', 'previous_role_released': True, 'transfer_contract_valid': True,
                'reasons': ['previous role absent in registry; use the standard transfer contract']}
    if holder.get('available'):
        return {'decision': 'request_release', 'previous_role_released': False, 'transfer_contract_valid': False,
                'reasons': ['holder is reachable: ask it to relinquish its own claim, then re-list roles']}
    reasons.append('holder unavailable and still holds its role: standard transfer cannot be validated')
    iso = ['no isolated successor workspace supplied'] if not (successor_path and old_path) else \
        verify_isolated_worktree(successor_path, chain[-1]['git_head'], old_path)
    if iso:
        return {'decision': 'blocked', 'previous_role_released': False, 'transfer_contract_valid': False, 'reasons': reasons + iso}
    return {'decision': 'proceed_isolated', 'previous_role_released': False, 'transfer_contract_valid': False,
            'reasons': reasons + ['verified isolated worktree; reconcile old owner output only after review']}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('append'); a.add_argument('chain'); a.add_argument('--task', required=True)
    a.add_argument('--root', default='.'); a.add_argument('--note', default=''); a.add_argument('--git-head'); a.add_argument('files', nargs='+')
    v = sub.add_parser('verify'); v.add_argument('chain'); v.add_argument('--root')
    i = sub.add_parser('isolation'); i.add_argument('path'); i.add_argument('--base', required=True); i.add_argument('--old', required=True)
    args = p.parse_args()
    if args.cmd == 'append':
        print(json.dumps(append_checkpoint(args.chain, args.task, args.root, args.files, args.note, args.git_head)))
        return
    errors = verify_chain(load_chain(args.chain), args.root) if args.cmd == 'verify' else verify_isolated_worktree(args.path, args.base, args.old)
    if errors: raise SystemExit('\n'.join(errors))
    print(f'{args.cmd} passed')


if __name__ == '__main__': main()
