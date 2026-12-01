import json
import copy
import multiprocessing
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
        import jarvis
        with tempfile.TemporaryDirectory() as tmp:
            snapshot={'plan_version':'1.0','mission_digest':'digest/1','activities':[],'local_blockers':[],'global_blockers':[],'failures':[],'suspended':False,'checkpoint_ref':None,'checkpoint_digest':None}
            first=jarvis.record_continuity(tmp,'m',snapshot,'resume/1')
            second=jarvis.record_continuity(tmp,'m',snapshot,'resume/1')
            self.assertEqual(first['seq'],second['seq'])
            self.assertEqual(len(jarvis.events(tmp,'m')),1)
            self.assertEqual(jarvis.mission_state(tmp,'m')['continuity'],snapshot)
            with self.assertRaisesRegex(ValueError,'different continuity state'):
                jarvis.record_continuity(tmp,'m',{**snapshot,'global_blockers':['stop']},'resume/1')
            with self.assertRaisesRegex(ValueError,'checkpoint'):
                jarvis.record_continuity(tmp,'m',{**snapshot,'suspended':True},'resume/2')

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
            snapshot={'plan_version':'1.0','mission_digest':e2e.providers.mission_digest(mission),'activities':[{'id':x['id'],'status':'pending','attempt':0,'evidence_ref':None} for x in mission['continuity']['activities']],
                      'local_blockers':[],'global_blockers':[],'failures':[],'suspended':False,'checkpoint_ref':None,'checkpoint_digest':None}
            snapshot['activities'][0].update(status='passed',attempt=1,evidence_ref='evidence/contract')
            jarvis.record_continuity(tmp,mission['mission_id'],snapshot,'snapshot/1')
            next_activity=mission['continuity']['activities'][1]
            self.assertEqual(jarvis.claim_continuity_activity(tmp,mission,next_activity['id'],'r1','claim/3',{'checked_at':jarvis._now(),'valid_until':'2099-01-01T00:00:00Z','claims':[]},'/tmp/wt')['decision'],'admit')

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
