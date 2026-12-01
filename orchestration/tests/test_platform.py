import json
import copy
import multiprocessing
import os
import shutil
import sys
import tempfile
from unittest.mock import patch
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import e2e
import jarvis
from validate import validate, validate_execution_for_mission, validate_handoff


def _emit10(h):
    for _ in range(10): jarvis.emit(h, 'agent.state', 'm', {'agent_id': 'a', 'state': 'running'})


def continuity_snapshot(mission, statuses=None, failures=None):
    statuses = statuses or {}
    activities, evidence = [], []
    for item in mission['continuity']['activities']:
        status, attempt = statuses.get(item['id'], ('pending', 0))
        ref = f'evidence/{item["id"]}' if status in ('passed', 'failed', 'waived', 'not_applicable') else None
        activities.append({'id': item['id'], 'status': status, 'attempt': attempt, 'evidence_ref': ref})
        if ref: evidence.append({'ref': ref, 'status': 'observed'})
    for failure in failures or []:
        if not any(row['ref'] == failure['evidence_ref'] for row in evidence):
            evidence.append({'ref': failure['evidence_ref'], 'status': 'observed'})
    return {'plan_version': '1.0', 'mission_digest': e2e.providers.mission_digest(mission), 'activities': activities,
            'evidence': evidence, 'local_blockers': [], 'global_blockers': [], 'failures': failures or [],
            'suspended': False, 'checkpoint_ref': None, 'checkpoint_digest': None, 'recovery_refs': []}


class PlatformTests(unittest.TestCase):
    def test_routing_history_cli_prints_list_and_exit_codes(self):
        import contextlib, io
        def run(*argv):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf): code = jarvis.main(list(argv))
            return code, json.loads(buf.getvalue())
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run('--home', d, 'routing-history'), (0, []))
            jarvis.emit(Path(d), 'routing.decided', 'M-1', {'decision': 'defer', 'mode': None, 'candidate': None, 'why': 'x'})
            code, out = run('--home', d, 'routing-history')
            self.assertEqual(code, 0); self.assertEqual([(r['mission'], r['decision']) for r in out], [('M-1', 'defer')])
            self.assertEqual(run('verify', str(Path(d) / 'empty'))[0], 1)  # dict with ok: false still exits 1

    def test_e2e_all_stages_on_v05_contracts(self):
        r = e2e.run()
        self.assertTrue(r['ok'], r); self.assertEqual([s['stage'] for s in r['stages']], list(jarvis.STAGES))
        self.assertEqual((r['status'], r['mission_status']), ('OFFLINE_VALIDATED', 'complete'))
        self.assertEqual([s['detail']['recovered'] for s in r['stages'] if s['stage'] == 'recovery'], [False])

    def test_e2e_recovery_from_tampered_checkpoint(self):
        r = e2e.run(tamper_checkpoint=True)
        rec = next(s for s in r['stages'] if s['stage'] == 'recovery')
        self.assertTrue(r['ok']); self.assertTrue(rec['detail']['recovered']); self.assertTrue(rec['detail']['detected'])


    def test_continuity_event_is_idempotent_and_projects_snapshot(self):
        mission = next(iter(e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)['missions'].values()))['mission']
        with tempfile.TemporaryDirectory() as tmp:
            snapshot=continuity_snapshot(mission)
            first=jarvis.record_continuity(tmp,mission,snapshot,'resume/1')
            second=jarvis.record_continuity(tmp,mission,snapshot,'resume/1')
            self.assertEqual(first['seq'],second['seq'])
            self.assertEqual(len(jarvis.events(tmp,mission['mission_id'])),1)
            self.assertEqual(jarvis.mission_state(tmp,mission['mission_id'])['continuity'],snapshot)
            with self.assertRaisesRegex(ValueError,'different continuity state'):
                jarvis.record_continuity(tmp,mission,{**snapshot,'global_blockers':[{'scope':'all'}]},'resume/1')
            with self.assertRaisesRegex(ValueError,'checkpoint'):
                jarvis.record_continuity(tmp,mission,{**snapshot,'suspended':True},'resume/2')
            with self.assertRaisesRegex(SystemExit,'requires --mission-file'):
                jarvis.main(['--home',tmp,'emit','continuity.recorded',mission['mission_id'],'--data',json.dumps({'idempotency_key':'cli/1','snapshot':snapshot})])

    def test_continuity_cli_validates_snapshot_against_canonical_mission(self):
        mission = next(iter(e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)['missions'].values()))['mission']
        aid = mission['continuity']['activities'][0]['id']
        invalid = continuity_snapshot(mission,{aid:('passed',1)})
        invalid['activities'][0]['evidence_ref'] = None; invalid['evidence'] = []
        with tempfile.TemporaryDirectory() as tmp:
            mission_file=Path(tmp)/'mission.json'; mission_file.write_text(json.dumps(mission))
            args=['--home',tmp,'emit','continuity.recorded',mission['mission_id'],'--mission-file',str(mission_file),
                  '--data',json.dumps({'idempotency_key':'cli/invalid','snapshot':invalid})]
            with self.assertRaisesRegex(ValueError,'lacks observed evidence'):
                jarvis.main(args)

    def test_continuity_claim_is_atomic_and_resume_safe(self):
        import e2e, jarvis
        mission = next(iter(e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)['missions'].values()))['mission']
        first = mission['continuity']['activities'][0]
        with tempfile.TemporaryDirectory() as tmp:
            a = jarvis.claim_continuity_activity(tmp, mission, first['id'], 'r1', 'claim/1', {'checked_at':jarvis._now(),'valid_until':'2099-01-01T00:00:00Z','claims':[]}, '/tmp/wt')
            replay = jarvis.claim_continuity_activity(tmp, mission, first['id'], 'r1', 'claim/1', {'checked_at':jarvis._now(),'valid_until':'2099-01-01T00:00:00Z','claims':[]}, '/tmp/wt')
            competing = jarvis.claim_continuity_activity(tmp, mission, first['id'], 'r1', 'claim/2', {'checked_at':jarvis._now(),'valid_until':'2099-01-01T00:00:00Z','claims':[]}, '/tmp/wt')
            self.assertEqual(a['decision'], 'admit')
            self.assertEqual(replay['decision'], 'resume')
            self.assertEqual(competing['decision'], 'defer')
            changed=copy.deepcopy(mission); changed['objective'] += ' changed'
            digest_mismatch=jarvis.claim_continuity_activity(tmp, changed, first['id'], 'r1', 'claim/1', {'checked_at':jarvis._now(),'valid_until':'2099-01-01T00:00:00Z','claims':[]}, '/tmp/wt')
            self.assertEqual(digest_mismatch['decision'], 'blocked')
            self.assertEqual(jarvis.claim_continuity_activity(tmp, mission, 'wrong', 'r1', 'claim/1', {'checked_at':jarvis._now(),'valid_until':'2099-01-01T00:00:00Z','claims':[]}, '/tmp/wt')['decision'], 'blocked')
            snapshot=continuity_snapshot(mission, {first['id']:('passed',1)})
            jarvis.record_continuity(tmp,mission,snapshot,'snapshot/1')
            next_activity=mission['continuity']['activities'][1]
            self.assertEqual(jarvis.claim_continuity_activity(tmp,mission,next_activity['id'],'r1','claim/3',{'checked_at':jarvis._now(),'valid_until':'2099-01-01T00:00:00Z','claims':[]},'/tmp/wt')['decision'],'admit')

    def test_retry_claim_is_single_use_and_cannot_change_round(self):
        from concurrent.futures import ThreadPoolExecutor
        mission = next(iter(e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)['missions'].values()))['mission']
        aid = mission['continuity']['activities'][0]['id']
        failure = {'id':'failure-1','activity_id':aid,'round_id':'r1','attempt':1,'fingerprint':'fp-1',
                   'evidence_ref':'evidence/failure','repair_ref':None,'category':'test','phase':'unit',
                   'environment':'local','symptom':'assertion failed','criteria':[]}
        failed = continuity_snapshot(mission,{aid:('failed',1)},[failure])
        obs={'checked_at':jarvis._now(),'valid_until':'2099-01-01T00:00:00Z','claims':[]}
        with tempfile.TemporaryDirectory() as tmp:
            jarvis.record_continuity(tmp,mission,failed,'failed/1')
            self.assertEqual(jarvis.claim_continuity_activity(tmp,mission,aid,'r1','no-repair',obs,'/tmp/wt','repair/1')['decision'],'defer')
            repaired = copy.deepcopy(failed); repaired['evidence'].append({'ref':'repair/1','status':'observed'})
            jarvis.record_continuity(tmp,mission,repaired,'repair/1')
            def retry(key, round_id='r1'):
                return jarvis.claim_continuity_activity(tmp,mission,aid,round_id,key,obs,'/tmp/wt','repair/1')['decision']
            self.assertEqual(retry('wrong-round','r2'),'circuit_open')
            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes=list(pool.map(lambda key: retry(key),('retry/1','retry/2')))
            self.assertEqual(sorted(outcomes),['admit','circuit_open'])
            self.assertEqual(retry('new-round','r2'),'circuit_open')

    def test_failed_snapshot_requires_failure_and_repair_evidence(self):
        mission = next(iter(e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)['missions'].values()))['mission']
        aid = mission['continuity']['activities'][0]['id']
        invalid = continuity_snapshot(mission,{aid:('failed',1)})
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError,'failed state lacks a failure record'):
                jarvis.record_continuity(tmp,mission,invalid,'failed/no-record')
        self.assertEqual(__import__('resilience').retry_admission([],aid,'r1','repair/1')['decision'],'defer')
        failure = {'id':'f','activity_id':aid,'round_id':'r1','attempt':1,'fingerprint':'fp','evidence_ref':'evidence/f',
                   'repair_ref':None,'category':'test','phase':'unit','environment':'local','symptom':'failed','criteria':[]}
        self.assertEqual(__import__('resilience').retry_admission([failure],aid,'r1')['decision'],'defer')

    def test_snapshot_rollback_and_unobserved_terminal_evidence_are_rejected(self):
        mission = next(iter(e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)['missions'].values()))['mission']
        aid = mission['continuity']['activities'][0]['id']
        with tempfile.TemporaryDirectory() as tmp:
            passed = continuity_snapshot(mission,{aid:('passed',1)})
            jarvis.record_continuity(tmp,mission,passed,'snapshot/passed')
            stale = continuity_snapshot(mission)
            with self.assertRaisesRegex(ValueError,'completed activity is immutable'):
                jarvis.record_continuity(tmp,mission,stale,'snapshot/rollback')
            invalid = continuity_snapshot(mission,{aid:('passed',1)})
            invalid['activities'][0]['evidence_ref'] = None
            invalid['evidence'] = []
            with self.assertRaisesRegex(ValueError,'lacks observed evidence'):
                jarvis.record_continuity(tmp,mission,invalid,'snapshot/no-evidence')

    def test_truncated_journal_quarantines_tail_and_requires_full_snapshot_before_resume(self):
        mission = next(iter(e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)['missions'].values()))['mission']
        aid = mission['continuity']['activities'][0]['id']
        obs={'checked_at':jarvis._now(),'valid_until':'2099-01-01T00:00:00Z','claims':[]}
        with tempfile.TemporaryDirectory() as tmp:
            completed = continuity_snapshot(mission,{aid:('passed',1)})
            jarvis.record_continuity(tmp,mission,completed,'snapshot/completed')
            tail = b'{"at":"now","data":{},"mission":"' + mission['mission_id'].encode() + b'","seq":'
            with (Path(tmp)/'events.jsonl').open('ab') as journal: journal.write(tail); journal.flush(); os.fsync(journal.fileno())
            jarvis.emit(tmp,'routing.decided',mission['mission_id'],{'decision':'defer'})
            backup = next(Path(tmp).glob('events.jsonl.corrupt-*'))
            self.assertEqual(backup.read_bytes(),tail)
            self.assertEqual(jarvis.mission_state(tmp,mission['mission_id'])['continuity']['activities'][0]['status'],'passed')
            blocked=jarvis.claim_continuity_activity(tmp,mission,aid,'r1','claim/blocked',obs,'/tmp/wt')
            self.assertEqual(blocked['decision'],'blocked')
            reconciled=copy.deepcopy(completed); reconciled['recovery_refs']=[backup.name]
            jarvis.record_continuity(tmp,mission,reconciled,'snapshot/reconciled')
            self.assertFalse((Path(tmp)/'events.recovery-required.json').exists())
            repeated=jarvis.claim_continuity_activity(tmp,mission,aid,'r1','claim/completed',obs,'/tmp/wt')
            self.assertEqual(repeated['decision'],'defer')

    def test_journal_corruption_before_tail_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'events.jsonl'
            path.write_bytes(b'{invalid json}\n{"v":"1.0","seq":2,"at":"now","type":"agent.state","mission":"m","data":{}}\n')
            with self.assertRaisesRegex(ValueError,'corruption before final record'):
                jarvis.events(tmp)
            self.assertFalse(list(Path(tmp).glob('events.jsonl.corrupt-*')))

    def test_claim_replay_after_activity_completed_is_not_authorized(self):
        mission = next(iter(e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)['missions'].values()))['mission']
        activity = mission['continuity']['activities'][0]['id']
        obs={'checked_at':jarvis._now(),'valid_until':'2099-01-01T00:00:00Z','claims':[]}
        with tempfile.TemporaryDirectory() as tmp:
            claim=jarvis.claim_continuity_activity(tmp,mission,activity,'r1','same-key',obs,'/tmp/wt')
            self.assertEqual(claim['decision'],'admit')
            done=continuity_snapshot(mission,{activity:('passed',1)})
            jarvis.record_continuity(tmp,mission,done,'done')
            replay=jarvis.claim_continuity_activity(tmp,mission,activity,'r1','same-key',obs,'/tmp/wt')
            self.assertNotEqual(replay['decision'],'resume')

    def test_claim_replay_after_global_block_or_suspension_is_not_authorized(self):
        mission = next(iter(e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)['missions'].values()))['mission']
        activity = mission['continuity']['activities'][0]['id']
        obs={'checked_at':jarvis._now(),'valid_until':'2099-01-01T00:00:00Z','claims':[]}
        for stopper in ('global_blockers','suspended'):
            with self.subTest(stopper=stopper), tempfile.TemporaryDirectory() as tmp:
                self.assertEqual(jarvis.claim_continuity_activity(tmp,mission,activity,'r1','same-key',obs,'/tmp/wt')['decision'],'admit')
                stopped=continuity_snapshot(mission)
                stopped[stopper]=[{'scope':'all','reason':'hold'}] if stopper == 'global_blockers' else True
                if stopper == 'suspended':
                    stopped['checkpoint_ref']='checkpoint/1'; stopped['checkpoint_digest']='a'*64
                jarvis.record_continuity(tmp,mission,stopped,'stop')
                replay=jarvis.claim_continuity_activity(tmp,mission,activity,'r1','same-key',obs,'/tmp/wt')
                self.assertNotEqual(replay['decision'],'resume')

    def test_claim_replay_after_ownership_change_is_not_authorized(self):
        mission = next(iter(e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)['missions'].values()))['mission']
        activity = mission['continuity']['activities'][0]['id']; scope=mission['scope'][0]
        obs={'checked_at':jarvis._now(),'valid_until':'2099-01-01T00:00:00Z','claims':[]}
        changed={'checked_at':jarvis._now(),'valid_until':'2099-01-01T00:00:00Z','claims':[{'role':'executor','scope':scope,'agent':'other','worktree':'/tmp/other'}]}
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(jarvis.claim_continuity_activity(tmp,mission,activity,'r1','same-key',obs,'/tmp/wt')['decision'],'admit')
            replay=jarvis.claim_continuity_activity(tmp,mission,activity,'r1','same-key',changed,'/tmp/wt')
            self.assertEqual(replay['decision'],'defer')

    def test_legitimate_claim_replay_does_not_duplicate_claim(self):
        mission = next(iter(e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)['missions'].values()))['mission']
        activity = mission['continuity']['activities'][0]['id']
        obs={'checked_at':jarvis._now(),'valid_until':'2099-01-01T00:00:00Z','claims':[]}
        with tempfile.TemporaryDirectory() as tmp:
            first=jarvis.claim_continuity_activity(tmp,mission,activity,'r1','same-key',obs,'/tmp/wt')
            running=continuity_snapshot(mission,{activity:('running',1)})
            jarvis.record_continuity(tmp,mission,running,'running')
            replay=jarvis.claim_continuity_activity(tmp,mission,activity,'r1','same-key',obs,'/tmp/wt')
            self.assertEqual(first['decision'],'admit'); self.assertEqual(replay['decision'],'resume')
            claims=[e for e in jarvis.events(tmp,mission['mission_id']) if e['type']=='continuity.claimed']
            self.assertEqual(len(claims),1)

    def _quarantine_known_mission_tail(self, home, mission):
        tail=b'{"at":"now","data":{},"mission":"'+mission['mission_id'].encode()+b'","seq":'
        with (Path(home)/'events.jsonl').open('ab') as journal: journal.write(tail); journal.flush(); os.fsync(journal.fileno())
        jarvis.events(home)
        return tail, next(Path(home).glob('events.jsonl.corrupt-*'))

    def test_recovery_same_key_completes_ack_after_append_interruption(self):
        mission = next(iter(e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)['missions'].values()))['mission']
        with tempfile.TemporaryDirectory() as tmp:
            _,backup=self._quarantine_known_mission_tail(tmp,mission)
            snapshot=continuity_snapshot(mission); snapshot['recovery_refs']=[backup.name]
            with patch.object(jarvis,'_acknowledge_recovery',side_effect=OSError('simulated interruption')):
                with self.assertRaisesRegex(OSError,'simulated interruption'):
                    jarvis.record_continuity(tmp,mission,snapshot,'reconcile/same')
            self.assertTrue((Path(tmp)/'events.recovery-required.json').exists())
            before=len(jarvis.events(tmp,mission['mission_id']))
            jarvis.record_continuity(tmp,mission,snapshot,'reconcile/same')
            self.assertFalse((Path(tmp)/'events.recovery-required.json').exists())
            self.assertEqual(len(jarvis.events(tmp,mission['mission_id'])),before)

    def test_partial_multi_mission_reconciliation_is_idempotent(self):
        mission_a = next(iter(e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)['missions'].values()))['mission']
        mission_b=copy.deepcopy(mission_a); mission_b['mission_id'] += '-second'; mission_b['objective'] += ' second'
        obs={'checked_at':jarvis._now(),'valid_until':'2099-01-01T00:00:00Z','claims':[]}
        with tempfile.TemporaryDirectory() as tmp:
            jarvis.record_continuity(tmp,mission_a,continuity_snapshot(mission_a),'initial/a')
            jarvis.record_continuity(tmp,mission_b,continuity_snapshot(mission_b),'initial/b')
            tail=b'{"at":"now","data":{},"mission":"'+mission_b['mission_id'].encode()+b'","seq":'
            with (Path(tmp)/'events.jsonl').open('ab') as journal: journal.write(tail); journal.flush(); os.fsync(journal.fileno())
            jarvis.events(tmp)
            backup=next(Path(tmp).glob('events.jsonl.corrupt-*'))
            for mission,key in ((mission_a,'reconcile/a'),(mission_a,'reconcile/a')):
                snap=continuity_snapshot(mission); snap['recovery_refs']=[backup.name]
                jarvis.record_continuity(tmp,mission,snap,key)
            marker=json.loads((Path(tmp)/'events.recovery-required.json').read_text())
            self.assertEqual(set(marker['resolved']),{mission_a['mission_id']})
            blocked=jarvis.claim_continuity_activity(tmp,mission_b,mission_b['continuity']['activities'][0]['id'],'r1','blocked/b',obs,'/tmp/wt')
            self.assertEqual(blocked['decision'],'blocked')
            snap=continuity_snapshot(mission_b); snap['recovery_refs']=[backup.name]
            jarvis.record_continuity(tmp,mission_b,snap,'reconcile/b')
            self.assertFalse((Path(tmp)/'events.recovery-required.json').exists())
            self.assertEqual(backup.read_bytes(),tail)

    def test_inconclusive_recovery_evidence_preserves_global_blocker(self):
        mission = next(iter(e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)['missions'].values()))['mission']
        with tempfile.TemporaryDirectory() as tmp:
            tail=b'{not-json-without-a-mission'
            with (Path(tmp)/'events.jsonl').open('ab') as journal: journal.write(tail); journal.flush(); os.fsync(journal.fileno())
            jarvis.events(tmp)
            marker=Path(tmp)/'events.recovery-required.json'; before=marker.read_bytes()
            snapshot=continuity_snapshot(mission)
            with self.assertRaisesRegex(ValueError,'no recoverable mission ID'):
                jarvis.record_continuity(tmp,mission,snapshot,'inconclusive/unknown')
            self.assertEqual(marker.read_bytes(),before)
            self.assertEqual(next(Path(tmp).glob('events.jsonl.corrupt-*')).read_bytes(),tail)

    def test_validate_execution_for_mission_proves_four_continuity_guards(self):
        mission = next(iter(e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)['missions'].values()))['mission']
        def base():
            execution=e2e.execution_for(mission,'abcdef012345')
            execution['state']='implementing'
            for a in execution['continuity']['activities']:
                a.update(status='pending',attempt=0,evidence_ref=None)
            execution['continuity']['local_blockers']=[]
            return execution
        execution=base(); execution['continuity']['mission_digest']='sha256:'+'0'*64
        self.assertIn('continuity: mission digest differs from the canonical plan',validate_execution_for_mission(mission,execution))
        execution=base(); execution['continuity']['activities'][0].update(status='passed',attempt=1,evidence_ref='unobserved')
        self.assertTrue(any('terminal state lacks observed evidence' in e for e in validate_execution_for_mission(mission,execution)))
        execution=base(); execution['continuity']['activities'][1].update(status='passed',attempt=1,evidence_ref=execution['evidence'][0]['ref'])
        self.assertTrue(any('advanced before its dependencies' in e for e in validate_execution_for_mission(mission,execution)))
        execution=base(); execution['continuity']['local_blockers']=[{'activity_id':mission['continuity']['activities'][0]['id'],'reason':'blocked','scope':'docs/runbook','origin':'test','condition':'x','owner':'operator','next_action':'fix'}]
        execution['continuity']['activities'][1].update(status='passed',attempt=1,evidence_ref=execution['evidence'][0]['ref'])
        self.assertTrue(any('local blocker descendant is active or passed' in e for e in validate_execution_for_mission(mission,execution)))

    def test_continuity_claim_defers_on_unknown_stale_or_conflicting_ownership(self):
        import e2e, jarvis
        mission = next(iter(e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)['missions'].values()))['mission']
        aid=mission['continuity']['activities'][0]['id']
        with tempfile.TemporaryDirectory() as tmp:
            base={'checked_at':jarvis._now(),'valid_until':'2099-01-01T00:00:00Z','claims':[]}
            self.assertEqual(jarvis.claim_continuity_activity(tmp,mission,aid,'r','k')['decision'],'defer')
            stale={**base,'valid_until':'2000-01-01T00:00:00Z'}
            self.assertEqual(jarvis.claim_continuity_activity(tmp,mission,aid,'r','k',stale,'/tmp/wt')['decision'],'defer')
            conflict={**base,'claims':[{'role':'other','scope':mission['scope'][0],'agent':'active-agent'}]}
            self.assertEqual(jarvis.claim_continuity_activity(tmp,mission,aid,'r','k',conflict,'/tmp/wt')['decision'],'defer')

    def test_continuity_acceptance_requires_timestamp_reason_and_waiver_evidence(self):
        import copy, e2e
        mission = next(iter(e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)['missions'].values()))['mission']
        ex=e2e.execution_for(mission,'abcdef012345')
        self.assertEqual(validate('execution',ex),[])
        bad=copy.deepcopy(ex); bad['acceptance'][0].update(status='blocked',recorded_at=None,reason=None); bad['state']='blocked'; bad['blockers']=['fixture blocker']
        errors=validate('execution',bad)
        self.assertTrue(any('timestamp required' in x for x in errors)); self.assertTrue(any('reason required' in x for x in errors))
        waived=copy.deepcopy(ex); waived['acceptance'][0].update(status='waived',authorization_ref='missing/approval'); waived['state']='blocked'; waived['blockers']=['waiver pending review']
        self.assertTrue(any('waiver requires observed authorization' in x for x in validate('execution',waived)))

    def test_ownership_mutation_is_detected_as_unsafe_admission(self):
        import e2e, jarvis, resilience
        from unittest.mock import patch
        mission=next(iter(e2e.pipeline.analyze(*e2e.fixtures(),e2e.NOW)['missions'].values()))['mission']
        aid=mission['continuity']['activities'][0]['id']; scope=mission['scope'][0]
        obs={'checked_at':jarvis._now(),'valid_until':'2099-01-01T00:00:00Z','claims':[{'role':'other','scope':scope,'agent':'active-owner'}]}
        with tempfile.TemporaryDirectory() as safe, tempfile.TemporaryDirectory() as mutant:
            expected=jarvis.claim_continuity_activity(safe,mission,aid,'r','safe',obs,'/tmp/wt')
            self.assertEqual(expected['decision'],'defer')
            with patch('resilience.can_claim',return_value=[]):
                defect=jarvis.claim_continuity_activity(mutant,mission,aid,'r','mutant',obs,'/tmp/wt')
            self.assertEqual(defect['decision'],'admit')  # disabling the ownership guard violates the asserted safe outcome above

    def test_simultaneous_claims_cannot_start_duplicate_activity(self):
        from concurrent.futures import ThreadPoolExecutor
        import e2e, jarvis
        mission=next(iter(e2e.pipeline.analyze(*e2e.fixtures(),e2e.NOW)['missions'].values()))['mission']
        aid=mission['continuity']['activities'][0]['id']
        obs={'checked_at':jarvis._now(),'valid_until':'2099-01-01T00:00:00Z','claims':[]}
        with tempfile.TemporaryDirectory() as tmp:
            def attempt(key): return jarvis.claim_continuity_activity(tmp,mission,aid,'r',key,obs,'/tmp/wt')['decision']
            with ThreadPoolExecutor(max_workers=2) as pool: outcomes=list(pool.map(attempt,['parallel/1','parallel/2']))
        self.assertEqual(sorted(outcomes),['admit','defer'])

    def test_extra_mission_gate_cannot_be_omitted_from_complete_execution(self):
        snap, ctx, recs = e2e.fixtures()
        analysis = e2e.pipeline.analyze(snap, ctx, recs, e2e.NOW)
        iid = analysis['prioritization']['ranking'][0]['id']
        mission = copy.deepcopy(analysis['missions'][iid]['mission'])
        extra = next(g for g in ('contract', 'core_e2e', 'client_e2e') if g not in mission['quality_gates']['gates'])
        mission['quality_gates']['spec_required_gates'].append(extra)
        ex = e2e.execution_for(mission, 'abcdef012345')
        self.assertEqual(validate_execution_for_mission(mission, ex), [])
        ex['tests'] = [t for t in ex['tests'] if t['id'] != extra]
        ex['required_gates'].remove(extra)
        self.assertEqual(validate('execution', ex), [])
        self.assertIn('quality: execution gates differ from mission requirements', validate_execution_for_mission(mission, ex))

    def test_completed_handoff_checks_canonical_mission(self):
        snap, ctx, recs = e2e.fixtures()
        analysis = e2e.pipeline.analyze(snap, ctx, recs, e2e.NOW)
        iid = analysis['prioritization']['ranking'][0]['id']
        mission = analysis['missions'][iid]['mission']
        complete = e2e.execution_for(mission, 'abcdef012345')
        previous = copy.deepcopy(complete); previous['state'] = 'validating'
        self.assertEqual(validate_handoff(previous, complete, mission=mission), [])
        self.assertIn('quality: mission contract required for completed handoff', validate_handoff(previous, complete))
        legacy = copy.deepcopy(complete); legacy.pop('required_gates')
        self.assertEqual(validate('execution', legacy), [])
        self.assertIn('quality: mission gate inventory missing from execution', validate_execution_for_mission(mission, legacy))

    def test_e2e_negative_scenarios_stop_at_the_right_stage(self):
        cases = {
            'no authorization context': (dict(context={'authorizations': {}, 'workspaces': {}, 'claims': [], 'available_gates': []}), 'discovery'),
            'missing required gate': (dict(drop_gate=True), 'validation'),
            'conservation without operator authorization': (dict(operator_authorized=False), 'routing'),
            'provider quota inside reserve': (dict(registry_mod=lambda r: [dict(x, quota=dict(x['quota'], used_percent=95)) if x['provider'] == 'copilot' else x for x in r]), 'readiness'),
        }
        for name, (kw, stage) in cases.items():
            r = e2e.run(**kw)
            self.assertFalse(r['ok'], name); self.assertEqual(r['failed_at'], stage, name); self.assertEqual(r['mission_status'], 'blocked', name)

    def test_events_reject_unknown_and_track_state(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError): jarvis.emit(d, 'nope', 'm')
            with self.assertRaises(ValueError): jarvis.emit(d, 'stage.completed', 'm', {'stage': 'bogus'})
            jarvis.emit(d, 'mission.created', 'm'); jarvis.emit(d, 'stage.completed', 'm', {'stage': 'discovery'})
            jarvis.emit(d, 'routing.decided', 'm', {'decision': 'defer'}); jarvis.emit(d, 'mission.blocked', 'm', {'reason': 'quota'})
            st = jarvis.mission_state(d, 'm')
            self.assertEqual((st['status'], st['blocked_reason'], st['next_stage']), ('blocked', 'quota', 'context'))
            self.assertEqual(jarvis.routing_history(d)[0]['decision'], 'defer')
            self.assertEqual([e['seq'] for e in jarvis.events(d)], [1, 2, 3, 4])
            self.assertEqual(jarvis.mission_state(d, 'other')['status'], 'unknown')

    def test_compat_and_doctor(self):
        self.assertTrue(jarvis.compat()['ok']); self.assertTrue(jarvis.doctor()['ok'])
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); (root / 'contracts').mkdir(); (root / 'contracts' / 'x.json').write_text(json.dumps({'version': '9.0'}))
            self.assertEqual(jarvis.compat(root)['unsupported'], ['x.json']); self.assertFalse(jarvis.doctor(root=root)['ok'])

    def test_install_upgrade_rollback_and_tamper(self):
        with tempfile.TemporaryDirectory() as d:
            t = Path(d)
            self.assertEqual(jarvis.install(t, '1')['previous'], None); self.assertEqual(jarvis.install(t, '2')['previous'], '1')
            with self.assertRaises(ValueError): jarvis.install(t, '2')
            self.assertTrue(jarvis.verify_install(t)['ok'])
            (t / 'versions' / '2' / 'efficiency.py').write_text('# tampered\n')
            self.assertFalse(jarvis.verify_install(t)['ok'])
            self.assertEqual(jarvis.rollback(t)['current'], '1'); self.assertTrue(jarvis.verify_install(t)['ok'])
            with self.assertRaises(ValueError): jarvis.rollback(t)

    def test_rollback_integrity_version_validation_and_reinstall(self):
        with tempfile.TemporaryDirectory() as d:
            t = Path(d)
            with self.assertRaises(ValueError): jarvis.install(t, '../x')
            jarvis.install(t, '1'); jarvis.install(t, '2')
            (t / 'versions' / '1' / 'efficiency.py').write_text('# tampered\n')
            with self.assertRaises(ValueError): jarvis.rollback(t)
            self.assertEqual(jarvis.verify_install(t)['version'], '2')
            (t / 'versions' / '3').mkdir()  # leftover of a crashed install
            self.assertEqual(jarvis.install(t, '3')['installed'], '3'); self.assertTrue(jarvis.verify_install(t)['ok'])

    def test_install_failure_leaves_current_intact(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as src:
            t = Path(d); jarvis.install(t, '1')
            with self.assertRaises(FileNotFoundError): jarvis.install(t, '2', src=src)
            self.assertEqual(jarvis.verify_install(t), {'ok': True, 'version': '1'})
            self.assertFalse((t / 'versions' / '2').exists())

    def test_install_rejects_source_mutation_during_copy(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / 'src'; shutil.copytree(jarvis.ROOT, src, ignore=shutil.ignore_patterns('__pycache__'))
            target = Path(d) / 'target'; original = jarvis._hash_payload; calls = 0
            def mutate(root):
                nonlocal calls
                calls += 1
                if Path(root) == src and calls == 2: (src / 'jarvis.py').write_text('changed')
                return original(root)
            with patch.object(jarvis, '_hash_payload', side_effect=mutate):
                with self.assertRaisesRegex(ValueError, 'integrity mismatch'): jarvis.install(target, '1', src=src)
            self.assertFalse((target / 'versions' / '1').exists())

    def test_installed_manifest_only_excludes_generated_root_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / 'src'; shutil.copytree(jarvis.ROOT, src, ignore=shutil.ignore_patterns('__pycache__'))
            (src / 'examples' / 'MANIFEST.json').write_text('{"fixture": true}')
            target = Path(d) / 'target'
            jarvis.install(target, '1', src=src)
            self.assertTrue(jarvis.verify_install(target)['ok'])
            (target / 'versions' / '1' / 'examples' / 'MANIFEST.json').write_text('{"fixture": false}')
            self.assertFalse(jarvis.verify_install(target)['ok'])

    def test_route_blocks_invalid_registry(self):
        recs = json.loads((jarvis.ROOT / 'examples/providers-fixture.json').read_text())
        self.assertNotEqual(jarvis.route(recs, 'low')['decision'], 'invalid_registry')
        broken = json.loads(json.dumps(recs)); broken[0]['quota']['state'] = 'available'; broken[0]['quota']['source_ref'] = None
        for bad in (broken, [], {}, [*recs, 'x'], [*recs, {'provider': 'x'}]):
            out = jarvis.route(bad, 'low')
            self.assertEqual((out['decision'], out['candidate']), ('invalid_registry', None)); self.assertTrue(out['errors'])

    def test_events_concurrent_writers_get_unique_sequence(self):
        with tempfile.TemporaryDirectory() as h:
            ps = [multiprocessing.Process(target=_emit10, args=(h,)) for _ in range(6)]
            [x.start() for x in ps]; [x.join() for x in ps]
            seqs = [json.loads(l)['seq'] for l in (Path(h) / 'events.jsonl').read_text().splitlines()]
            self.assertEqual(sorted(seqs), list(range(1, 61)))

    def test_installed_e2e_detects_broken_payload(self):
        with tempfile.TemporaryDirectory() as t:
            jarvis.install(t, '1'); self.assertTrue(jarvis._installed_e2e(t))
            shutil.rmtree(Path(t) / 'versions/1/examples'); self.assertFalse(jarvis._installed_e2e(t))

    def test_agent_state_requires_payload_and_boundary_reserve(self):
        with tempfile.TemporaryDirectory() as h:
            with self.assertRaises(ValueError): jarvis.emit(h, 'agent.state', 'm', {})
            self.assertFalse((Path(h) / 'events.jsonl').exists())

    def test_concurrent_upgrades_keep_chain(self):
        with tempfile.TemporaryDirectory() as t:
            jarvis.install(t, '1'); ps = [multiprocessing.Process(target=jarvis.install, args=(t, v)) for v in ('2', '3')]
            [x.start() for x in ps]; [x.join() for x in ps]
            st = jarvis._read_state(t); self.assertIn(st['current'], ('2', '3')); self.assertIn(st['previous'], ('1', '2', '3')); self.assertNotEqual(st['current'], st['previous'])

    def test_smoke(self):
        self.assertTrue(jarvis.smoke()['ok'])


if __name__ == '__main__': unittest.main()
