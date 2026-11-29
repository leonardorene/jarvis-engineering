import json
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import e2e
import jarvis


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

    def test_smoke(self):
        self.assertTrue(jarvis.smoke()['ok'])


if __name__ == '__main__': unittest.main()
