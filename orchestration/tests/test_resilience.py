import json
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from resilience import (append_checkpoint, can_claim, load_chain, ownership_conflicts, recovery_plan,
                        verify_chain, verify_isolated_worktree)


def git(cwd, *a):
    return subprocess.run(['git', '-C', str(cwd), *a], check=True, capture_output=True, text=True).stdout.strip()


class ChainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.f = self.tmp / 'a.txt'; self.f.write_text('1')
        self.chain = self.tmp / 'chain.jsonl'

    def test_incremental_chain_detects_tampering_and_file_drift(self):
        append_checkpoint(self.chain, 'T', self.tmp, ['a.txt'], 'first', 'abc')
        self.f.write_text('2')
        append_checkpoint(self.chain, 'T', self.tmp, ['a.txt'], 'second', 'abc')
        entries = load_chain(self.chain)
        self.assertEqual(verify_chain(entries, self.tmp), [])
        self.f.write_text('3')
        self.assertIn('a.txt: changed since checkpoint', verify_chain(entries, self.tmp))
        entries[0]['note'] = 'edited'
        self.assertTrue(any('digest mismatch' in e or 'broken link' in e for e in verify_chain(entries)))
        with self.assertRaises(ValueError): append_checkpoint(self.chain, 'OTHER', self.tmp, ['a.txt'], 'x')


class OwnershipTests(unittest.TestCase):
    def test_conflicting_claims(self):
        claims = [{'role': 'exec', 'scope': 's', 'agent': 'a', 'worktree': '/w/a'}]
        self.assertEqual(ownership_conflicts(claims), [])
        self.assertEqual(len(can_claim(claims, {'role': 'exec2', 'scope': 's', 'agent': 'b'})), 1)
        self.assertEqual(len(can_claim(claims, {'role': 'x', 'scope': 'y', 'agent': 'b', 'worktree': '/w/a'})), 1)
        self.assertEqual(can_claim(claims, {'role': 'exec', 'scope': 's', 'agent': 'a'}), [])


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.main = self.tmp / 'main'; self.main.mkdir()
        git(self.main, 'init', '-q', '-b', 'owner'); git(self.main, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'base')
        self.base = git(self.main, 'rev-parse', 'HEAD')
        (self.main / 'w.txt').write_text('x')
        append_checkpoint(self.tmp / 'c.jsonl', 'T', self.main, ['w.txt'], 'cp', self.base)
        self.chain = load_chain(self.tmp / 'c.jsonl')
        self.succ = self.tmp / 'succ'
        git(self.main, 'worktree', 'add', '-q', '-b', 'successor', str(self.succ), self.base)
        self.claims = [{'role': 'exec', 'scope': 's', 'agent': 'old'}]

    def test_isolated_worktree_passes_and_shared_checkout_fails(self):
        self.assertEqual(verify_isolated_worktree(self.succ, self.base, self.main), [])
        self.assertTrue(verify_isolated_worktree(self.main, self.base, self.main))

    def test_dirty_worktree_fails(self):
        (self.succ / 'junk').write_text('x')
        self.assertIn('successor worktree is not clean', verify_isolated_worktree(self.succ, self.base, self.main))

    def test_orphaned_owner_never_validates_transfer(self):
        gone = {'agent': 'old', 'available': False}
        blocked = recovery_plan(self.chain, gone, self.claims)
        self.assertEqual((blocked['decision'], blocked['previous_role_released']), ('blocked', False))
        ok = recovery_plan(self.chain, gone, self.claims, self.succ, self.main)
        self.assertEqual(ok['decision'], 'proceed_isolated')
        self.assertFalse(ok['previous_role_released']); self.assertFalse(ok['transfer_contract_valid'])

    def test_reachable_holder_must_release_and_released_role_transfers(self):
        self.assertEqual(recovery_plan(self.chain, {'agent': 'old', 'available': True}, self.claims)['decision'], 'request_release')
        self.assertEqual(recovery_plan(self.chain, {'agent': 'old', 'available': True}, [])['decision'], 'transfer')

    def test_broken_chain_blocks(self):
        self.chain[0]['note'] = 'tampered'
        self.assertEqual(recovery_plan(self.chain, {'agent': 'old', 'available': True}, [])['decision'], 'blocked')


if __name__ == '__main__': unittest.main()
