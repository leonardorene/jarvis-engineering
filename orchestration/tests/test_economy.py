import copy
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from economy import context_plan, delivery_report
from test_contracts import record


def metrics(tokens=True):
    n = None
    counts = lambda p: {'passed': p, 'failed': n, 'blocked': n, 'pending': n, 'waived': n, 'not_applicable': n}
    m = {'contract_version': '1.0', 'task_id': 'ISSUE-1', 'provider': 'provider-a', 'model': 'model-a', 'reasoning': 'medium',
         'started_at': None, 'ended_at': None, 'elapsed_seconds': 60 if tokens else n,
         'tokens_input': 100 if tokens else n, 'tokens_output': 50 if tokens else n, 'delegations': 1,
         'human_interventions': n, 'review_cycles': n, 'rework_cycles': n, 'tests': counts(1), 'acceptance': counts(1),
         'outcome': 'complete', 'artifacts': ['results/1']}
    fields = ['tests.passed', 'acceptance.passed', 'delegations'] + (['elapsed_seconds', 'tokens_input', 'tokens_output'] if tokens else [])
    m['measurements'] = [{'field': f, 'source_ref': 'results/1', 'status': 'observed'} for f in fields]
    return m


class EconomyTests(unittest.TestCase):
    def test_context_plan_scales_and_is_progressive(self):
        low, high = context_plan('low'), context_plan('high')
        self.assertIn('--budget 500', low['bootstrap']); self.assertIn('--budget 2000', high['bootstrap'])
        budgets = [int(s.split('--budget ')[1].split()[0]) for s in low['search_stages']]
        self.assertEqual(budgets, sorted(budgets)); self.assertGreaterEqual(budgets[0], 500)

    def test_measured_delivery(self):
        r = delivery_report([{'execution': record(), 'metrics': metrics()}])
        self.assertEqual((r['accepted'], r['measured'], r['tokens_total_measured'], r['tokens_per_measured_delivery']), (1, 1, 150, 150))
        self.assertEqual(r['deliveries'][0]['delegations'], 1); self.assertNotIn('attempts', r['deliveries'][0])

    def test_accepted_without_telemetry_is_still_accepted(self):
        for m in (metrics(False), None):
            r = delivery_report([{'execution': record(), 'metrics': m}])
            self.assertEqual((r['accepted'], r['measured'], r['tokens_total_measured']), (1, 0, None))

    def test_mixed_averages_use_measured_only_and_unaccepted_is_excluded(self):
        blocked = copy.deepcopy(record()); blocked['state'] = 'blocked'
        r = delivery_report([{'execution': record(), 'metrics': metrics()}, {'execution': record(), 'metrics': None},
                             {'execution': blocked, 'metrics': metrics()}])
        self.assertEqual((r['submitted'], r['accepted'], r['measured'], r['tokens_per_measured_delivery']), (3, 2, 1, 150))

    def test_inconsistent_metrics_do_not_reject_the_delivery(self):
        bad = metrics(); bad['tests']['passed'] = 5
        r = delivery_report([{'execution': record(), 'metrics': bad}])
        self.assertEqual((r['accepted'], r['measured']), (1, 0))


if __name__ == '__main__': unittest.main()
