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
            'provider quota inside reserve': (dict(registry_mod=lambda r: [dict(x, quota=dict(x['quota'], used_percent=95)) if x['provider'] == 'standin' else x for x in r]), 'readiness'),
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

    def test_role_policy_version_compatibility_is_scoped(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); contracts = root / 'contracts'; contracts.mkdir()
            role = contracts / 'role-routing-policy.json'
            role.write_text(json.dumps({'version': '1.1'}))
            self.assertTrue(jarvis.compat(root)['ok'])
            (contracts / 'other.json').write_text(json.dumps({'version': '1.1'}))
            self.assertEqual(jarvis.compat(root)['unsupported'], ['other.json'])
            role.write_text(json.dumps({'version': '1.0'}))
            self.assertEqual(jarvis.compat(root)['unsupported'], ['other.json', 'role-routing-policy.json'])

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

    def test_installed_v2_demo_runs_from_payload(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d)
            jarvis.install(target, 'v2-fixture')
            self.assertTrue(jarvis._installed_v2_demo(target))

    def test_smoke(self):
        self.assertTrue(jarvis.smoke()['ok'])


if __name__ == '__main__': unittest.main()
