import json
import multiprocessing
import shutil
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import e2e
import jarvis


def _emit10(h):
    for _ in range(10): jarvis.emit(h, 'agent.state', 'm', {'agent_id': 'a', 'state': 'running'})


class PlatformTests(unittest.TestCase):
    def test_e2e_all_stages_on_v05_contracts(self):
        r = e2e.run()
        self.assertTrue(r['ok'], r); self.assertEqual([s['stage'] for s in r['stages']], list(jarvis.STAGES))
        self.assertEqual((r['status'], r['mission_status']), ('OFFLINE_VALIDATED', 'complete'))
        self.assertEqual([s['detail']['recovered'] for s in r['stages'] if s['stage'] == 'recovery'], [False])

    def test_e2e_recovery_from_tampered_checkpoint(self):
        r = e2e.run(tamper_checkpoint=True)
        rec = next(s for s in r['stages'] if s['stage'] == 'recovery')
        self.assertTrue(r['ok']); self.assertTrue(rec['detail']['recovered']); self.assertTrue(rec['detail']['detected'])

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

    def test_route_blocks_invalid_registry(self):
        recs = json.loads((jarvis.ROOT / 'examples/providers-2026-11-29.json').read_text())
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
