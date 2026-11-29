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
        ci = [{'name': 'u', 'status': 'pass', 'at': 1}]
        ev = {i: {'completed': True, 'merged': True, 'profile': 'service_logic', 'gates': {'unit': 'pass'}}}
        self.assertEqual(p.release_readiness(a, [i], ci, ev), {'ready': True, 'reasons': []})
        bad = lambda **k: p.release_readiness(a, [i], k.get('ci', ci), k.get('ev', ev))
        self.assertIn('no CI results', bad(ci=[])['reasons'])
        self.assertFalse(bad(ci=[{'name': 'u', 'status': 'fail', 'at': 1}])['ready'])
        self.assertIn(f'{i}: merge not evidenced', p.release_readiness(a, [i], ci)['reasons'])
        self.assertIn(f'{i}: quality profile not declared', p.release_readiness(a, [i], ci, {i: {'completed': True, 'merged': True}})['reasons'])
        self.assertIn(f'{i}: gate unit not passed', bad(ev={i: {'completed': True, 'merged': True, 'profile': 'service_logic', 'gates': {}}})['reasons'])
        self.assertIn(f'{i}: gate independent_review not passed', bad(ev={i: {'completed': True, 'merged': True, 'profile': 'high_risk', 'gates': {'unit': 'pass', 'integration': 'pass', 'e2e': 'pass'}}})['reasons'])
        self.assertIn(f'{i}: completion (not cancellation) not evidenced', bad(ev={i: {'merged': True, 'profile': 'service_logic', 'gates': {'unit': 'pass'}}})['reasons'])
        self.assertFalse(p.release_readiness(a, ['NOPE'], ci)['ready']); self.assertFalse(p.release_readiness(a, [], ci)['ready'])
        notclosed = next(x['id'] for x in a['readiness'] if x['status'] != 'closed')
        self.assertIn(notclosed, p.release_readiness(a, [notclosed], ci)['reasons'][0])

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


if __name__ == '__main__': unittest.main()
