import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from resilience import (protect_tree, restore_tree, partial_preserved, DRILL_MARKER, append_checkpoint, can_claim, load_chain, ownership_conflicts, recovery_plan,
                        verify_chain, verify_isolated_worktree)


def git(cwd, *a):
    return subprocess.run(['git', '-C', str(cwd), *a], check=True, capture_output=True, text=True).stdout.strip()


class ChainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.f = self.tmp / 'a.txt'; self.f.write_text('1')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.chain = self.tmp / 'chain.jsonl'

    def test_incremental_chain_detects_tampering_and_file_drift(self):
        append_checkpoint(self.chain, 'DRILL-XFER-1', self.tmp, ['a.txt'], 'first', 'abc')
        self.f.write_text('2')
        append_checkpoint(self.chain, 'DRILL-XFER-1', self.tmp, ['a.txt'], 'second', 'abc')
        entries = load_chain(self.chain)
        self.assertEqual(verify_chain(entries, self.tmp), [])
        self.f.write_text('3')
        self.assertIn('a.txt: changed since checkpoint', verify_chain(entries, self.tmp))
        entries[0]['note'] = 'edited'
        self.assertTrue(any('digest mismatch' in e or 'broken link' in e for e in verify_chain(entries)))
        with self.assertRaises(ValueError): append_checkpoint(self.chain, 'OTHER', self.tmp, ['a.txt'], 'x')

    def test_restore_uses_anchored_checkpoint_content(self):
        from resilience import restore_checkpoint
        self.f.write_text('checkpoint bytes\n')
        entry = append_checkpoint(self.chain, 'RESTORE-1', self.tmp, ['a.txt'], 'known good', 'abc')
        self.f.write_text('corrupt\n')
        self.assertEqual(restore_checkpoint(load_chain(self.chain), self.tmp, entry['entry_sha256']), ['a.txt'])
        self.assertEqual(self.f.read_text(), 'checkpoint bytes\n')
        with self.assertRaisesRegex(ValueError, 'anchor mismatch'):
            restore_checkpoint(load_chain(self.chain), self.tmp, '0' * 64)

    def test_capture_rejects_escape_and_cli_redacts_private_bytes(self):
        outside = self.tmp.parent / (self.tmp.name + '-outside-checkpoint.txt'); outside.write_text('private bytes')
        self.addCleanup(outside.unlink)
        for rel in (f'../{outside.name}', str(outside)):
            with self.assertRaisesRegex(ValueError, 'unsafe checkpoint path'):
                append_checkpoint(self.chain, 'SAFE-1', self.tmp, [rel], 'unsafe')
        self.assertFalse(self.chain.exists())
        self.f.write_text('private bytes')
        result = subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / 'resilience.py'), 'append', str(self.chain), '--task', 'SAFE-1', '--root', str(self.tmp), 'a.txt'], capture_output=True, text=True, check=True)
        self.assertNotIn('private bytes', result.stdout)
        self.assertNotIn('contents', result.stdout)
        self.assertEqual(self.chain.stat().st_mode & 0o777, 0o600)

    def test_restore_ignores_preexisting_fixed_temp_symlink(self):
        from resilience import restore_checkpoint
        entry = append_checkpoint(self.chain, 'SAFE-2', self.tmp, ['a.txt'], 'known good')
        outside = self.tmp.parent / (self.tmp.name + '-outside-restore.txt'); outside.write_text('keep')
        self.addCleanup(outside.unlink)
        (self.tmp / 'a.txt.restore-tmp').symlink_to(outside)
        self.f.write_text('corrupt')
        restore_checkpoint(load_chain(self.chain), self.tmp, entry['entry_sha256'])
        self.assertEqual(outside.read_text(), 'keep')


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
        (self.main / 'w.txt').write_text('x')
        git(self.main, 'init', '-q', '-b', 'owner'); git(self.main, 'add', 'w.txt')
        git(self.main, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', 'base')
        self.base = git(self.main, 'rev-parse', 'HEAD')
        append_checkpoint(self.tmp / 'c.jsonl', 'DRILL-XFER-1', self.main, ['w.txt'], 'cp', self.base)
        self.chain = load_chain(self.tmp / 'c.jsonl')
        self.succ = self.tmp / 'succ'
        git(self.main, 'worktree', 'add', '-q', '-b', 'successor', str(self.succ), self.base)
        self.claims = [{'role': 'exec', 'scope': 's', 'agent': 'original-executor'}]

    def test_isolated_worktree_passes_and_shared_checkout_fails(self):
        self.assertEqual(verify_isolated_worktree(self.succ, self.base, self.main), [])
        self.assertTrue(verify_isolated_worktree(self.main, self.base, self.main))

    def test_dirty_worktree_fails(self):
        (self.succ / 'junk').write_text('x')
        self.assertIn('successor worktree is not clean', verify_isolated_worktree(self.succ, self.base, self.main))

    def protect(self):
        for p in [self.main, *self.main.rglob('*')]:
            if '.git' not in p.parts: os.chmod(p, 0o555 if p.is_dir() else 0o444)
        self.addCleanup(lambda: [os.chmod(p, 0o755 if p.is_dir() else 0o644) for p in [self.main, *self.main.rglob('*')]])

    def test_worktree_isolation_is_not_write_isolation(self):
        gone = {'agent': 'original-executor', 'available': False}
        plan = recovery_plan(self.chain, gone, self.claims, self.succ, self.main)
        self.assertEqual(plan['decision'], 'blocked')
        self.assertEqual((plan['worktree_isolated'], plan['write_permission_isolated']), (True, False))

    @unittest.skipIf(os.geteuid() == 0, 'root bypasses permission bits')
    def test_orphaned_owner_proceeds_only_with_write_protection_and_never_validates_transfer(self):
        self.protect()
        gone = {'agent': 'original-executor', 'available': False}
        self.assertEqual(recovery_plan(self.chain, gone, self.claims)['decision'], 'blocked')
        ok = recovery_plan(self.chain, gone, self.claims, self.succ, self.main)
        self.assertEqual(ok['decision'], 'proceed_isolated')
        self.assertEqual((ok['previous_role_released'], ok['transfer_contract_valid']), (False, False))
        self.assertEqual((ok['worktree_isolated'], ok['write_permission_isolated']), (True, True))

    def test_recovered_file_hash_mismatch_blocks(self):
        gone = {'agent': 'original-executor', 'available': False}
        (self.succ / 'w.txt').write_text('tampered')
        plan = recovery_plan(self.chain, gone, self.claims, self.succ, self.main)
        self.assertEqual(plan['decision'], 'blocked'); self.assertIn('w.txt: changed since checkpoint', plan['reasons'])
        (self.succ / 'w.txt').unlink()
        self.assertIn('w.txt: missing', recovery_plan(self.chain, gone, [], self.succ)['reasons'])

    def test_absent_role_alone_does_not_validate_transfer(self):
        gone = {'agent': 'original-executor', 'available': False}
        plan = recovery_plan(self.chain, gone, [], self.succ)
        self.assertEqual((plan['decision'], plan['transfer_contract_valid']), ('blocked', False))
        ev = Path(__file__).resolve().parents[1] / 'evidence/ownership-transfer-2026-11-29'
        load = lambda n: json.loads((ev / n).read_text())
        prev, cur, transfer = load('checkpoint1-partial.json'), load('handoff-result.json'), load('transfer.json')
        no_transfer = recovery_plan(self.chain, gone, [], self.succ, handoff=(prev, cur, None))
        self.assertEqual((no_transfer['decision'], no_transfer['transfer_contract_valid']), ('blocked', False))
        broken = copy.deepcopy(transfer); broken['previous_role_released'] = False
        self.assertEqual(recovery_plan(self.chain, gone, [], self.succ, handoff=(prev, cur, broken))['transfer_contract_valid'], False)
        ok = recovery_plan(self.chain, gone, [], self.succ, handoff=(prev, cur, transfer))
        self.assertEqual((ok['decision'], ok['transfer_contract_valid']), ('transfer', True))

    def test_records_of_another_task_or_owner_cannot_authorize_transfer(self):
        ev = Path(__file__).resolve().parents[1] / 'evidence/ownership-transfer-2026-11-29'
        load = lambda n: json.loads((ev / n).read_text())
        prev, cur, transfer = load('checkpoint1-partial.json'), load('handoff-result.json'), load('transfer.json')
        gone = {'agent': 'original-executor', 'available': False}
        for mutate in (lambda: prev['task'].update(id='OTHER'), lambda: cur['task'].update(id='OTHER')):
            mutate()
        plan = recovery_plan(self.chain, gone, [], self.succ, handoff=(prev, cur, transfer))
        self.assertEqual((plan['decision'], plan['transfer_contract_valid']), ('blocked', False))
        self.assertIn('different task', plan['reasons'][0])
        prev, cur, transfer = load('checkpoint1-partial.json'), load('handoff-result.json'), load('transfer.json')
        other = copy.deepcopy(transfer); other['task_id'] = 'OTHER'
        self.assertEqual(recovery_plan(self.chain, gone, [], self.succ, handoff=(prev, cur, other))['decision'], 'blocked')
        stranger = {'agent': 'someone-else', 'available': False}
        plan = recovery_plan(self.chain, stranger, [], self.succ, handoff=(prev, cur, transfer))
        self.assertEqual((plan['decision'], plan['transfer_contract_valid']), ('blocked', False))

    def test_permission_changes_are_scoped_marked_and_restored(self):
        d = self.tmp / 'scratch'; d.mkdir(); (d / 'f').write_text('x')
        with self.assertRaises(ValueError): protect_tree(d)
        (d / DRILL_MARKER).write_text('')
        before = {str(p): p.stat().st_mode for p in [d, *d.rglob('*')]}
        saved = protect_tree(d)
        self.assertFalse(os.access(d / 'f', os.W_OK) and os.geteuid() != 0)
        restore_tree(d, saved)
        self.assertEqual(before, {str(p): p.stat().st_mode for p in [d, *d.rglob('*')]})
        with self.assertRaises(ValueError): protect_tree(self.tmp)

    def test_partial_work_must_survive_unchanged(self):
        partial = "def add(a, b):\n    return a + b\n\ndef mul(a, b):\n    raise NotImplementedError\n"
        good = "def add(a, b):\n    return a + b\n\ndef mul(a, b):\n    return a * b\n"
        rewritten = "def add(a, b):\n    return b + a\n\ndef mul(a, b):\n    return a * b\n"
        self.assertTrue(partial_preserved(partial.replace("    raise NotImplementedError\n", ""), good))
        self.assertFalse(partial_preserved(partial, rewritten))

    def test_orphan_recovery_evidence_is_consistent_and_clean(self):
        ev = Path(__file__).resolve().parents[1] / 'evidence/orphan-recovery-2026-11-29'
        chain = [json.loads(l) for l in (ev / 'checkpoint-chain.jsonl').read_text().splitlines()]
        self.assertEqual((len(chain), verify_chain(chain)), (3, []))
        plan = json.loads((ev / 'recovery-plan.json').read_text())
        self.assertEqual((plan['decision'], plan['previous_role_released'], plan['transfer_contract_valid']), ('proceed_isolated', False, False))
        partial = (ev / 'ops.partial.py').read_text().replace('def mul(a, b):\n    raise NotImplementedError\n', '')
        self.assertTrue(partial_preserved(partial, (ev / 'ops.final.py').read_text()))
        text = ''.join(p.read_text() for p in ev.iterdir())
        for leak in ('/Users/', '7da2ae49', '4211e1a2', '732677e5'): self.assertNotIn(leak, text)

    def test_reachable_holder_must_release(self):
        self.assertEqual(recovery_plan(self.chain, {'agent': 'original-executor', 'available': True}, self.claims)['decision'], 'request_release')

    def test_broken_chain_blocks(self):
        self.chain[0]['note'] = 'tampered'
        self.assertEqual(recovery_plan(self.chain, {'agent': 'original-executor', 'available': True}, [])['decision'], 'blocked')


if __name__ == '__main__': unittest.main()

class ContinuityTests(unittest.TestCase):
    def setUp(self):
        from resilience import continuity_errors
        self.plan = {'version':'1.0','criteria':[{'id':'AC-001','acceptance_index':0,'required':True}],
                     'activities':[{'id':'contract','depends_on':[],'criteria':[],'scope':['x'],'required':True},
                                   {'id':'work','depends_on':['contract'],'criteria':['AC-001'],'scope':['x'],'required':True},
                                   {'id':'checkpoint','depends_on':['work'],'criteria':['AC-001'],'scope':['x'],'required':True}]}

    def test_graph_rejects_unknown_nodes_cycles_and_unmapped_acceptance(self):
        from resilience import continuity_errors
        self.assertEqual(continuity_errors(self.plan,1,['x']),[])
        bad=copy.deepcopy(self.plan); bad['activities'][0]['depends_on']=['missing']
        self.assertTrue(any('unknown dependency' in e for e in continuity_errors(bad,1,['x'])))
        bad=copy.deepcopy(self.plan); bad['activities'][0]['depends_on']=['checkpoint']
        self.assertTrue(any('cycle' in e for e in continuity_errors(bad,1,['x'])))
        bad=copy.deepcopy(self.plan); bad['criteria'][0]['acceptance_index']=3
        self.assertTrue(continuity_errors(bad,1,['x']))

    def test_failure_aggregation_and_retry_circuit(self):
        from resilience import continuity_failures, retry_admission
        failures=[{'activity_id':'work','round_id':'r1','attempt':1,'category':'test','symptom':'failed','id':'f1'},
                  {'activity_id':'work','round_id':'r1','attempt':1,'category':'test','symptom':'failed','id':'f2'}]
        self.assertEqual(len(continuity_failures(failures)),1)
        self.assertEqual(retry_admission([], 'work','r1')['decision'],'admit')
        self.assertEqual(retry_admission(failures,'work','r1')['decision'],'defer')
        failures[0]['repair_ref']='patch/1'; failures[1]['repair_ref']='patch/1'
        self.assertEqual(retry_admission(failures,'work','r1','patch/2')['attempt'],2)
        failures.append({'activity_id':'work','round_id':'r1','attempt':2,'repair_ref':'patch/2'})
        self.assertEqual(retry_admission(failures,'work','r1','patch/3')['decision'],'circuit_open')
        self.assertEqual(retry_admission([], 'work','r1',global_stop=True)['decision'],'defer')

    def test_failure_groups_keep_independent_roots_and_occurrences(self):
        from resilience import continuity_failures
        rows=[{'activity_id':'a','root_cause':'disk','attempt':1,'criteria':['AC-001']},{'activity_id':'b','root_cause':'provider','attempt':1,'criteria':['AC-002']},{'activity_id':'a','root_cause':'disk','attempt':2,'criteria':['AC-001']}]
        groups=continuity_failures(rows)
        self.assertEqual(len(groups),2); self.assertEqual(len(groups[0]['occurrences']),2); self.assertTrue(groups[0]['criteria'])
