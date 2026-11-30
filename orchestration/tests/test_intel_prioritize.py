import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from intel_helpers import *
from intel import prioritize


def rank(mutate=None, benefit=None):
    ctx = context(); snap = snapshot()
    if mutate: mutate(snap, ctx)
    res = pipeline.analyze(snap, ctx, None, None, benefit)
    return [r['id'] for r in res['prioritization']['ranking']], res


class PrioritizeTests(unittest.TestCase):
    def test_only_ready_issues_are_ranked_in_priority_order(self):
        ids, res = rank()
        self.assertEqual(ids, ['SNL-3', 'SNL-8', 'SNL-10'])
        self.assertTrue(all(r['id'] not in ids for r in res['readiness'] if r['status'] != 'ready'))

    def test_original_priority_dominates(self):
        def m(s, c):
            for i in s['issues']:
                if i['id'] == 'SNL-10': i['priority'] = 1
        self.assertEqual(rank(m)[0][0], 'SNL-10')

    def test_unset_priority_ranks_last_and_is_labelled(self):
        def m(s, c):
            for i in s['issues']:
                if i['id'] == 'SNL-3': i['priority'] = None
        ids, res = rank(m)
        self.assertEqual(ids[-1], 'SNL-3'); self.assertEqual(res['prioritization']['ranking'][-1]['priority'], 'unknown')

    def test_dependents_break_priority_ties(self):
        def m(s, c):
            for i in s['issues']:
                if i['id'] in ('SNL-3', 'SNL-8', 'SNL-10'): i['priority'] = 3
        self.assertEqual(rank(m)[0][0], 'SNL-3')  # unblocks SNL-4

    def test_supplied_benefit_breaks_remaining_ties_and_is_echoed(self):
        def m(s, c):
            for i in s['issues']:
                if i['id'] in ('SNL-3', 'SNL-8', 'SNL-10'): i['priority'] = 3; i['blocks'] = []
                if i['id'] == 'SNL-4': i['blocked_by'] = []; i['state_type'] = 'completed'
        ids, res = rank(m, {'SNL-10': 5})
        self.assertEqual(ids[0], 'SNL-10'); self.assertEqual(res['prioritization']['ranking'][0]['known_benefit'], 5)

    def test_no_benefit_is_never_invented(self):
        _, res = rank()
        self.assertTrue(all(r['known_benefit'] is None for r in res['prioritization']['ranking']))
        self.assertIn('not estimated', res['prioritization']['estimates'])
        for r in res['prioritization']['ranking']: self.assertTrue({'effort', 'cost', 'value', 'estimate'}.isdisjoint(r))

    def test_lower_risk_first_when_all_else_equal(self):
        def m(s, c):
            for i in s['issues']:
                if i['id'] in ('SNL-3', 'SNL-8', 'SNL-10'): i['priority'] = 3; i['blocks'] = []
                if i['id'] == 'SNL-4': i['blocked_by'] = []; i['state_type'] = 'completed'
        self.assertEqual(rank(m)[0][0], 'SNL-10')

    def test_overlapping_ready_scopes_are_flagged_for_serialization(self):
        _, res = rank(); by = {r['id']: r for r in res['prioritization']['ranking']}
        self.assertEqual(by['SNL-3']['serialize_with'], ['SNL-8']); self.assertEqual(by['SNL-10']['serialize_with'], [])

    def test_blocked_dependency_chain_is_counted_transitively(self):
        issues = snapshot()['issues']; counts = prioritize.unblock_counts(issues, graph.analyze(issues)['deps'])
        self.assertEqual(counts['SNL-3'], 1); self.assertEqual(counts['SNL-1'], 2)

    def test_deterministic(self):
        self.assertEqual(rank()[1]['prioritization'], rank()[1]['prioritization'])


if __name__ == '__main__': unittest.main()
