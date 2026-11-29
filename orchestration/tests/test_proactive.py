import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import proactive as p


def snap():
    return {'tasks': [
        {'id': 'A', 'state': 'done', 'linear_state': 'done', 'github_state': 'merged', 'spec_state': 'implemented', 'files': ['a']},
        {'id': 'B', 'state': 'todo', 'depends_on': ['A'], 'priority': 2, 'files': ['b']},
        {'id': 'C', 'state': 'todo', 'depends_on': ['B'], 'priority': 1, 'files': ['c']},
        {'id': 'D', 'state': 'todo', 'depends_on': ['A'], 'priority': 2, 'files': ['d']},
        {'id': 'E', 'state': 'blocked', 'blocked_by': ['external approval']},
        {'id': 'F', 'state': 'done', 'linear_state': 'done', 'github_state': 'open'},
        {'id': 'G', 'state': 'in_progress', 'linear_state': 'in_progress', 'github_state': 'merged'}],
        'ci': [{'name': 'unit', 'status': 'pass', 'at': 1}, {'name': 'unit', 'status': 'fail', 'at': 2},
               {'name': 'lint', 'status': 'fail', 'at': 1}, {'name': 'lint', 'status': 'fail', 'at': 2}],
        'release': {'required': ['A', 'B']}}


class ProactiveTests(unittest.TestCase):
    def test_blocked_and_dependencies(self):
        b = {x['id']: x['reasons'] for x in p.blocked_tasks(snap())}
        self.assertEqual(set(b), {'C', 'E'}); self.assertIn('pending dependency B', b['C'])
        self.assertEqual(p.pending_dependencies(snap()), [('C', 'B')])
        missing = {'tasks': [{'id': 'X', 'state': 'todo', 'depends_on': ['ghost']}]}
        self.assertEqual(p.pending_dependencies(missing), [('X', 'ghost')])

    def test_divergences(self):
        kinds = {(d['id'], d['kind']) for d in p.divergences(snap())}
        self.assertEqual(kinds, {('F', 'linear_done_github_unmerged'), ('G', 'github_merged_linear_not_done')})

    def test_regressions(self):
        r = {x['name']: x['kind'] for x in p.regressions(snap())}
        self.assertEqual(r, {'unit': 'regression', 'lint': 'recurring_failure'})

    def test_release_readiness(self):
        r = p.release_readiness(snap())
        self.assertFalse(r['ready']); self.assertIn('B: not done', r['reasons']); self.assertIn('ci unit: fail', r['reasons'])
        ok = {'tasks': [{'id': 'A', 'state': 'done', 'github_state': 'merged'}], 'ci': [{'name': 'u', 'status': 'pass', 'at': 1}], 'release': {'required': ['A']}}
        self.assertEqual(p.release_readiness(ok), {'ready': True, 'reasons': []})
        self.assertFalse(p.release_readiness({'tasks': [], 'release': {}})['ready'])

    def test_next_missions_and_parallelism(self):
        self.assertEqual([m['id'] for m in p.next_missions(snap())], ['B', 'D'])  # B unblocks C
        self.assertEqual(p.parallel_opportunities(snap())['batches'][0], ['B', 'D', 'G'])

    def test_alert_dedup_and_read_only(self):
        s = snap(); before = repr(s)
        rep = p.health_report(s); self.assertEqual(repr(s), before); self.assertTrue(rep['read_only'])
        with tempfile.TemporaryDirectory() as d:
            seen = Path(d) / 'seen'
            first = p.new_alerts(rep['alerts'] + rep['alerts'][:1], seen)
            self.assertEqual(len(first), len(rep['alerts'])); self.assertEqual(p.new_alerts(rep['alerts'], seen), [])
            self.assertEqual(p.new_alerts([], seen), [])
            self.assertEqual(len(p.new_alerts(rep['alerts'], seen)), len(rep['alerts']))  # cleared then reappeared


if __name__ == '__main__': unittest.main()
