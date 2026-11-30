import json
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import proactive as p
from intel_helpers import context, pipeline, registry, snapshot


def analysis(): return pipeline.analyze(snapshot(), context(), registry())


class ProactiveTests(unittest.TestCase):
    def test_report_reuses_v05_and_is_read_only(self):
        a = analysis(); before = json.dumps(a, sort_keys=True)
        r = p.health_report(a, release_required=['SNL-1'])
        self.assertEqual(json.dumps(a, sort_keys=True), before); self.assertTrue(r['read_only'])
        self.assertEqual(r['counts'], a['counts'])
        self.assertEqual([m['id'] for m in r['next_missions']], [x['id'] for x in a['prioritization']['ranking'][:3]])
        self.assertEqual({b['id'] for b in p.blocked(a)}, {x['id'] for x in a['readiness'] if x['status'] == 'blocked'})

    def test_regressions(self):
        ci = [{'name': 'unit', 'status': 'pass', 'at': 1}, {'name': 'unit', 'status': 'fail', 'at': 2},
              {'name': 'lint', 'status': 'fail', 'at': 1}, {'name': 'lint', 'status': 'fail', 'at': 2}, {'name': 'ok', 'status': 'pass', 'at': 1}]
        self.assertEqual({x['name']: x['kind'] for x in p.regressions(ci)}, {'unit': 'regression', 'lint': 'recurring_failure'})

    def test_release_readiness(self):
        a = analysis(); i = next(x['id'] for x in a['readiness'] if x['status'] == 'closed')
        ci = [{'name': 'u', 'status': 'pass', 'at': 1, 'sha': SHA}]
        g = lambda **gs: {k: {'status': v, 'revision': SHA} for k, v in gs.items()}
        base = {'completed': True, 'merged': True, 'revision': SHA, 'profile': 'service_logic', 'gates': g(unit='pass')}
        ev = {i: base}
        self.assertEqual(p.release_readiness(a, [i], ci, ev, SHA), {'ready': True, 'revision': SHA, 'reasons': []})
        bad = lambda **k: p.release_readiness(a, [i], k.get('ci', ci), k.get('ev', ev), SHA)
        self.assertIn('no CI results', bad(ci=[])['reasons'])
        self.assertFalse(bad(ci=[{'name': 'u', 'status': 'fail', 'at': 1, 'sha': SHA}])['ready'])
        self.assertIn(f'{i}: merge not evidenced', p.release_readiness(a, [i], ci, None, SHA)['reasons'])
        self.assertIn(f'{i}: quality profile not declared', bad(ev={i: {**base, 'profile': None}})['reasons'])
        self.assertIn(f'{i}: gate unit not passed', bad(ev={i: {**base, 'gates': {}}})['reasons'])
        self.assertIn(f'{i}: gate independent_review not passed', bad(ev={i: {**base, 'profile': 'high_risk', 'gates': g(unit='pass', integration='pass', e2e='pass')}})['reasons'])
        self.assertIn(f'{i}: completion (not cancellation) not evidenced', bad(ev={i: {**base, 'completed': None}})['reasons'])
        self.assertFalse(p.release_readiness(a, ['NOPE'], ci, ev, SHA)['ready']); self.assertFalse(p.release_readiness(a, [], ci, ev, SHA)['ready'])
        notclosed = next(x['id'] for x in a['readiness'] if x['status'] != 'closed')
        self.assertIn(notclosed, p.release_readiness(a, [notclosed], ci, ev, SHA)['reasons'][0])


    def test_parallel_serializes_scope_conflicts(self):
        a = {'readiness': [{'id': 'A', 'status': 'ready', 'reasons': []}, {'id': 'B', 'status': 'ready', 'reasons': []}, {'id': 'C', 'status': 'blocked', 'reasons': []}],
             'graph': {'explicit': [], 'scope_conflicts': [{'issues': ['A', 'B']}]}}
        self.assertEqual(p.parallel_opportunities(a)['batches'], [['A'], ['B']])
        a['graph']['scope_conflicts'] = []
        self.assertEqual(p.parallel_opportunities(a)['batches'], [['A', 'B']])

    def test_dedup_and_reappearance(self):
        rep = p.health_report(analysis())
        with tempfile.TemporaryDirectory() as d:
            seen = Path(d) / 'seen'
            self.assertEqual(len(p.new_alerts(rep['alerts'] + rep['alerts'][:1], seen)), len(rep['alerts']))
            self.assertEqual(p.new_alerts(rep['alerts'], seen), [])
            self.assertEqual(p.new_alerts([], seen), [])
            self.assertEqual(len(p.new_alerts(rep['alerts'], seen)), len(rep['alerts']))

    def test_recommendations_are_proposals(self):
        self.assertTrue(all(r['auto_apply'] is False for r in p.recommend(analysis())))


SHA = 'a' * 40
OTHER = 'b' * 40


class ReleaseRevisionBindingTests(unittest.TestCase):
    """Increment B: completion/merge evidence, CI and quality gates must all be bound to the same immutable revision."""

    def setUp(self):
        self.a = analysis(); self.i = next(x['id'] for x in self.a['readiness'] if x['status'] == 'closed')
        self.ci = [{'name': 'unit', 'status': 'pass', 'at': 2, 'sha': SHA}]
        self.ev = {'completed': True, 'state_type': 'completed', 'merged': True, 'merge_commit': 'c' * 40, 'revision': SHA,
                   'profile': 'service_logic', 'gates': {'unit': {'status': 'pass', 'revision': SHA}}}

    def run_(self, ev=None, ci=None, revision=SHA):
        return p.release_readiness(self.a, [self.i], self.ci if ci is None else ci, {self.i: self.ev if ev is None else ev}, revision)

    def test_bound_evidence_is_ready(self):
        self.assertEqual(self.run_(), {'ready': True, 'revision': SHA, 'reasons': []})
        self.assertTrue(self.run_(revision='d' * 64, ev={**self.ev, 'revision': 'd' * 64, 'gates': {'unit': {'status': 'pass', 'revision': 'd' * 64}}},
                                  ci=[{'name': 'unit', 'status': 'pass', 'at': 1, 'sha': 'd' * 64}])['ready'])

    def test_missing_or_mutable_target_revision(self):
        r = self.run_(revision=None); self.assertFalse(r['ready']); self.assertIn('target revision not declared', r['reasons'])
        for rev in ('main', 'v1.0', SHA[:12], SHA.upper(), SHA + 'a', ''):
            r = self.run_(revision=rev)
            self.assertFalse(r['ready'], rev); self.assertIn('target revision is not an immutable full commit SHA', r['reasons'])

    def test_divergent_or_missing_issue_revision(self):
        r = self.run_(ev={**self.ev, 'revision': OTHER}); self.assertFalse(r['ready'])
        self.assertIn(f'{self.i}: evidence revision {OTHER} differs from target', r['reasons'])
        ev = dict(self.ev); del ev['revision']
        self.assertIn(f'{self.i}: evidence not bound to a revision', self.run_(ev=ev)['reasons'])
        self.assertIn(f'{self.i}: merge commit is not a full SHA', self.run_(ev={**self.ev, 'merge_commit': 'main'})['reasons'])

    def test_ci_from_other_sha_or_stale(self):
        r = self.run_(ci=[{'name': 'unit', 'status': 'pass', 'at': 1, 'sha': OTHER}])
        self.assertFalse(r['ready']); self.assertIn('ci unit: no run on target revision', r['reasons'])
        r = self.run_(ci=[{'name': 'unit', 'status': 'pass', 'at': 1}])  # legacy run without sha
        self.assertIn('ci unit: no run on target revision', r['reasons'])
        # a check that only ran (and failed) on an older SHA cannot vanish from the verdict
        r = self.run_(ci=self.ci + [{'name': 'lint', 'status': 'fail', 'at': 1, 'sha': OTHER}])
        self.assertFalse(r['ready']); self.assertIn('ci lint: no run on target revision', r['reasons'])
        # a later passing run on another SHA does not mask a failure on the target
        r = self.run_(ci=[{'name': 'unit', 'status': 'fail', 'at': 1, 'sha': SHA}, {'name': 'unit', 'status': 'pass', 'at': 2, 'sha': OTHER}])
        self.assertEqual(r['reasons'], ['ci unit: fail'])
        # the latest run on the target decides (re-run after a flake)
        self.assertTrue(self.run_(ci=[{'name': 'unit', 'status': 'fail', 'at': 1, 'sha': SHA}, {'name': 'unit', 'status': 'pass', 'at': 3, 'sha': SHA}])['ready'])

    def test_gates_incomplete_or_unbound(self):
        hr = {**self.ev, 'profile': 'high_risk', 'gates': {g: {'status': 'pass', 'revision': SHA} for g in ('unit', 'integration', 'e2e')}}
        self.assertEqual(self.run_(ev=hr)['reasons'], [f'{self.i}: gate independent_review not passed'])
        r = self.run_(ev={**self.ev, 'gates': {'unit': {'status': 'pass', 'revision': OTHER}}})
        self.assertEqual(r['reasons'], [f'{self.i}: gate unit passed on another revision'])
        r = self.run_(ev={**self.ev, 'gates': {'unit': 'pass'}})  # legacy format: readable, never ready
        self.assertEqual(r['reasons'], [f'{self.i}: gate unit not bound to a revision'])
        self.assertIn(f'{self.i}: gate unit not passed', self.run_(ev={**self.ev, 'gates': {'unit': {'status': 'fail', 'revision': SHA}}})['reasons'])
        self.assertIn(f'{self.i}: gate unit not passed', self.run_(ev={**self.ev, 'gates': ['unit']})['reasons'])

    def test_canceled_issue_rejected(self):
        for ev in ({**self.ev, 'state_type': 'canceled'}, {**self.ev, 'canceled': True}):
            r = self.run_(ev=ev); self.assertFalse(r['ready']); self.assertIn(f'{self.i}: issue canceled, not completed', r['reasons'])

    def test_health_report_and_cli_pass_revision(self):
        r = p.health_report(self.a, self.ci, [self.i], {self.i: self.ev}, SHA)
        self.assertTrue(r['release']['ready']); self.assertEqual(r['release']['revision'], SHA)
        self.assertIn('target revision not declared', p.health_report(self.a, self.ci, [self.i], {self.i: self.ev})['release']['reasons'])
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            files = {'a': self.a, 'ci': self.ci, 'ev': {self.i: self.ev}}
            for k, v in files.items(): (Path(d) / k).write_text(json.dumps(v))
            cmd = [sys.executable, str(Path(p.__file__)), str(Path(d) / 'a'), '--ci', str(Path(d) / 'ci'), '--evidence', str(Path(d) / 'ev'),
                   '--release-required', self.i]
            out = lambda *extra: json.loads(subprocess.run(cmd + list(extra), capture_output=True, text=True, check=True).stdout)['release']
            self.assertTrue(out('--revision', SHA)['ready'])
            self.assertFalse(out('--revision', OTHER)['ready']); self.assertFalse(out()['ready'])


if __name__ == '__main__': unittest.main()
